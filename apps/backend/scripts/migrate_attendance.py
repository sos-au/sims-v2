"""Migrate legacy attendance into sevadar_attendance, linked to the SEVADAR.

Legacy chain (verified 100% resolvable across all 122,528 rows):
  attandancemgmt_attendance.seva_id
    -> sevamgmt_seva.sevadar_id
    -> sevamgmt_sevadar.person_id
    -> sangat_person (first_name, last_name, mobile)
    -> new sevadar (matched by that key)

Each legacy row becomes one sevadar_attendance row (source=LEGACY) carrying its
scheduled/start/end times and, when the legacy team maps to an imported leaf,
the local ``seva_area_id`` as optional context. Attendance Register rows leave
that context unset. The primary link is always the new sevadar.

Idempotent: clears existing source=LEGACY rows first. Run in the app container:
  docker exec sims-backend-app-1 python -m scripts.migrate_attendance
"""

import sqlite3
from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from sqlmodel import Session, text

from app.core.database import engine
from app.models.base import new_uuid
from app.services.seva_service import EXCLUDED_AREA_NAMES

_STATE_TIMEZONES = {
    "VIC": "Australia/Melbourne",
    "NSW": "Australia/Sydney",
    "ACT": "Australia/Sydney",
    "QLD": "Australia/Brisbane",
    "SA": "Australia/Adelaide",
    "WA": "Australia/Perth",
    "TAS": "Australia/Hobart",
    "NT": "Australia/Darwin",
}


def key(fn: object, ln: object, mob: object) -> tuple[str, str, str]:
    return (
        str(fn or "").strip().lower(),
        str(ln or "").strip().lower(),
        str(mob or "").strip(),
    )


def clean_dt(value: object) -> str | None:
    # Legacy stores second-precision local wall-clock values.
    if value is None:
        return None
    text_value = value.isoformat(sep=" ") if isinstance(value, datetime) else str(value)
    return text_value[:19] or None


def centre_timezone(configured: str | None, state: str | None) -> ZoneInfo:
    timezone = (configured or "").strip()
    if not timezone:
        timezone = _STATE_TIMEZONES.get((state or "").strip().upper(), "Australia/Melbourne")
    return ZoneInfo(timezone)


def event_values(value: object, timezone: ZoneInfo) -> tuple[datetime | None, date | None]:
    cleaned = clean_dt(value)
    if cleaned is None:
        return None, None
    local = datetime.fromisoformat(cleaned).replace(tzinfo=None)
    valid_utc: set[datetime] = set()
    for fold in (0, 1):
        candidate = local.replace(tzinfo=timezone, fold=fold)
        candidate_utc = candidate.astimezone(UTC)
        round_trip = candidate_utc.astimezone(timezone).replace(tzinfo=None)
        if round_trip == local:
            valid_utc.add(candidate_utc.replace(tzinfo=None))

    zone_name = getattr(timezone, "key", str(timezone))
    if not valid_utc:
        raise ValueError(f"Nonexistent centre-local timestamp {cleaned!r} in {zone_name}")
    if len(valid_utc) > 1:
        raise ValueError(f"Ambiguous centre-local timestamp {cleaned!r} in {zone_name}")
    return next(iter(valid_utc)), local.date()


def attendance_area_is_excluded(row: object) -> bool:
    names = (
        getattr(row, "leaf_name", None),
        getattr(row, "area_name", None),
        getattr(row, "category_name", None),
    )
    codes = (
        getattr(row, "leaf_code", None),
        getattr(row, "area_code", None),
        getattr(row, "category_code", None),
    )
    return any(str(name or "").strip() in EXCLUDED_AREA_NAMES for name in names) or any(
        "ATTE" in str(code or "").upper() for code in codes
    )


def build_attendance_area_map(
    rows: Iterable[object],
) -> dict[tuple[object, object], object]:
    area_map: dict[tuple[object, object], object] = {}
    for row in rows:
        if attendance_area_is_excluded(row):
            continue
        catalogue_centre_id = getattr(row, "catalogue_centre_id", None)
        leaf_code = getattr(row, "leaf_code", None)
        leaf_id = getattr(row, "leaf_id", None)
        if catalogue_centre_id is None or leaf_code is None or leaf_id is None:
            continue
        area_map[(catalogue_centre_id, leaf_code)] = leaf_id
    return area_map


def main() -> None:
    lite = sqlite3.connect("legacy_db.sqlite3")
    lite.row_factory = sqlite3.Row
    inserted = skipped = duplicate_skipped = 0

    try:
        # --- legacy lookup maps --------------------------------------------
        seva_sevadar = {
            r["id"]: r["sevadar_id"]
            for r in lite.execute("SELECT id, sevadar_id FROM sevamgmt_seva")
        }
        seva_team = {
            r["id"]: r["assigned_team_id"]
            for r in lite.execute("SELECT id, assigned_team_id FROM sevamgmt_seva")
        }
        sevadar_person = {
            r["id"]: r["person_id"]
            for r in lite.execute("SELECT id, person_id FROM sevamgmt_sevadar")
        }
        person_key = {
            r["id"]: key(r["first_name"], r["last_name"], r["mobile"])
            for r in lite.execute("SELECT id, first_name, last_name, mobile FROM sangat_person")
        }

        with Session(engine) as s:
            # Resolve each sevadar timezone once, before bounded row batching.
            new_by_key: dict[tuple[str, str, str], set[str]] = defaultdict(set)
            timezone_by_sid: dict[str, ZoneInfo] = {}
            centre_by_sid: dict[str, str] = {}
            catalogue_centre_by_sid: dict[str, str] = {}
            for r in s.execute(
                text(
                    "SELECT sv.id sid, m.first_name fn, m.last_name ln, m.mobile mob, "
                    "m.centre_id centre_id, COALESCE(parent.id, c.id) catalogue_centre_id, "
                    "c.timezone, c.state FROM sevadar sv "
                    "JOIN sangat m ON m.id = sv.sangat_id "
                    "LEFT JOIN centre c ON c.id = m.centre_id "
                    "LEFT JOIN centre parent ON parent.id = c.parent_centre_id"
                )
            ):
                new_by_key[key(r.fn, r.ln, r.mob)].add(r.sid)
                timezone_by_sid[r.sid] = centre_timezone(r.timezone, r.state)
                centre_by_sid[r.sid] = r.centre_id
                catalogue_centre_by_sid[r.sid] = (
                    getattr(r, "catalogue_centre_id", None) or r.centre_id
                )

            # migrate_legacy stamps leaf area codes as SAD{legacy detail id}.
            code_to_area = build_attendance_area_map(
                s.execute(
                    text(
                        "SELECT leaf.id leaf_id, leaf.code leaf_code, "
                        "leaf.parent_centre_id catalogue_centre_id, "
                        "leaf.name leaf_name, "
                        "area.name area_name, area.code area_code, "
                        "category.name category_name, category.code category_code "
                        "FROM seva_area leaf "
                        "LEFT JOIN seva_area area ON area.id = leaf.parent_id "
                        "LEFT JOIN seva_area category ON category.id = area.parent_id "
                        "WHERE leaf.code LIKE 'SAD%'"
                    )
                )
            )

            try:
                s.execute(text("DELETE FROM sevadar_attendance WHERE source = 'LEGACY'"))

                ins = text(
                    "INSERT INTO sevadar_attendance "
                    "(id, sevadar_id, centre_id, seva_area_id, scheduled_time, "
                    "start_time, end_time, event_time, event_end_time, business_day, "
                    "source, capture_method, provenance_confidence, recorded_at, "
                    "import_batch_id, created_at, updated_at) "
                    "VALUES (:id, :sid, :centre_id, :area, :sch, :st, :en, "
                    ":event_time, :event_end_time, :business_day, 'LEGACY', "
                    "'IMPORT', 'UNKNOWN', :recorded_at, :import_batch_id, "
                    ":created_at, :updated_at)"
                )
                batch_size = 5000
                rows: list[dict[str, object]] = []
                open_session_keys: set[tuple[str, date]] = set()
                recorded_at = datetime.now(UTC).replace(tzinfo=None)
                import_batch_id = new_uuid()

                for r in lite.execute(
                    "SELECT scheduled_time, start_time, end_time, seva_id "
                    "FROM attandancemgmt_attendance"
                ):
                    sv = seva_sevadar.get(r["seva_id"])
                    pid = sevadar_person.get(sv) if sv is not None else None
                    person = person_key.get(pid) if pid is not None else None
                    candidates = new_by_key.get(person) if person else None
                    if not candidates or len(candidates) != 1:
                        skipped += 1
                        continue

                    sid = next(iter(candidates))
                    timezone = timezone_by_sid[sid]
                    scheduled_time, _ = event_values(r["scheduled_time"], timezone)
                    event_time, business_day = event_values(r["start_time"], timezone)
                    event_end_time, _ = event_values(r["end_time"], timezone)
                    if business_day is not None and event_end_time is None:
                        open_key = (sid, business_day)
                        if open_key in open_session_keys:
                            duplicate_skipped += 1
                            continue
                        open_session_keys.add(open_key)
                    rows.append(
                        {
                            "id": new_uuid(),
                            "sid": sid,
                            "centre_id": centre_by_sid[sid],
                            "area": code_to_area.get(
                                (
                                    catalogue_centre_by_sid[sid],
                                    f"SAD{seva_team.get(r['seva_id'])}",
                                )
                            ),
                            "sch": scheduled_time,
                            "st": event_time,
                            "en": event_end_time,
                            "event_time": event_time,
                            "event_end_time": event_end_time,
                            "business_day": business_day,
                            "recorded_at": recorded_at,
                            "import_batch_id": import_batch_id,
                            "created_at": recorded_at,
                            "updated_at": recorded_at,
                        }
                    )
                    if len(rows) >= batch_size:
                        s.execute(ins, rows)
                        inserted += len(rows)
                        rows = []

                if rows:
                    s.execute(ins, rows)
                    inserted += len(rows)
                s.commit()
            except Exception:
                s.rollback()
                raise
    finally:
        lite.close()

    print(f"attendance migrated:  {inserted}")
    print(f"skipped (unresolved): {skipped}")
    print(f"skipped (duplicate open session): {duplicate_skipped}")


if __name__ == "__main__":
    main()
