"""Migrate legacy attendance into sevadar_attendance, linked to the SEVADAR.

Legacy chain (verified 100% resolvable across all 122,528 rows):
  attandancemgmt_attendance.seva_id
    -> sevamgmt_seva.sevadar_id
    -> sevamgmt_sevadar.person_id
    -> sangat_person (first_name, last_name, mobile)
    -> new sevadar (matched by that key)

Each legacy row becomes one sevadar_attendance row (source=LEGACY) carrying its
scheduled/start/end times. seva_area_id is left null for historic rows — the
point of this migration is to attach attendance to the *person*, not a seva.

Idempotent: clears existing source=LEGACY rows first. Run in the app container:
  docker exec sims-backend-app-1 python -m scripts.migrate_attendance
"""

import sqlite3
from collections import defaultdict

from sqlmodel import Session, text

from app.core.database import engine
from app.models.base import new_uuid

lite = sqlite3.connect("legacy_db.sqlite3")
lite.row_factory = sqlite3.Row


def key(fn, ln, mob):
    return ((fn or "").strip().lower(), (ln or "").strip().lower(), (mob or "").strip())


def clean_dt(v):
    # Legacy stores 'YYYY-MM-DD HH:MM:SS' (some with microseconds). DATETIME has
    # no fractional seconds, so keep the leading 19 chars.
    return v[:19] if v else None


# --- legacy lookup maps ----------------------------------------------------
seva_sevadar = {
    r["id"]: r["sevadar_id"] for r in lite.execute("SELECT id, sevadar_id FROM sevamgmt_seva")
}
seva_team = {
    r["id"]: r["assigned_team_id"]
    for r in lite.execute("SELECT id, assigned_team_id FROM sevamgmt_seva")
}
sevadar_person = {
    r["id"]: r["person_id"] for r in lite.execute("SELECT id, person_id FROM sevamgmt_sevadar")
}
person_key = {
    r["id"]: key(r["first_name"], r["last_name"], r["mobile"])
    for r in lite.execute("SELECT id, first_name, last_name, mobile FROM sangat_person")
}

with Session(engine) as s:
    # new sevadar lookup by (first, last, mobile)
    new_by_key: dict[tuple, set] = defaultdict(set)
    for r in s.execute(
        text(
            "SELECT sv.id sid, m.first_name fn, m.last_name ln, m.mobile mob "
            "FROM sevadar sv JOIN sangat m ON m.id = sv.sangat_id"
        )
    ):
        new_by_key[key(r.fn, r.ln, r.mob)].add(r.sid)

    # Legacy seva area -> new seva_area: migrate_legacy stamped each leaf area's
    # code as 'SAD{seva_area_detail.id}', and a seva's assigned_team_id IS that
    # detail id. Deleted areas (e.g. Attendance Register) won't be found, so
    # their attendance keeps seva_area_id null -> shown as "General".
    code_to_area = {
        r.code: r.id
        for r in s.execute(text("SELECT id, code FROM seva_area WHERE code LIKE 'SAD%'"))
    }

    s.execute(text("DELETE FROM sevadar_attendance WHERE source = 'LEGACY'"))
    s.commit()

    ins = text(
        "INSERT INTO sevadar_attendance "
        "(id, sevadar_id, seva_area_id, scheduled_time, start_time, end_time, "
        "source, created_at, updated_at) "
        "VALUES (:id, :sid, :area, :sch, :st, :en, 'LEGACY', NOW(), NOW())"
    )
    BATCH = 5000
    rows: list[dict] = []
    inserted = skipped = 0

    for r in lite.execute(
        "SELECT scheduled_time, start_time, end_time, seva_id FROM attandancemgmt_attendance"
    ):
        sv = seva_sevadar.get(r["seva_id"])
        pid = sevadar_person.get(sv) if sv is not None else None
        k = person_key.get(pid) if pid is not None else None
        cands = new_by_key.get(k) if k else None
        if not cands or len(cands) != 1:
            skipped += 1
            continue
        rows.append(
            {
                "id": new_uuid(),
                "sid": next(iter(cands)),
                "area": code_to_area.get(f"SAD{seva_team.get(r['seva_id'])}"),
                "sch": clean_dt(r["scheduled_time"]),
                "st": clean_dt(r["start_time"]),
                "en": clean_dt(r["end_time"]),
            }
        )
        if len(rows) >= BATCH:
            s.execute(ins, rows)
            inserted += len(rows)
            rows = []
    if rows:
        s.execute(ins, rows)
        inserted += len(rows)
    s.commit()

print(f"attendance migrated:  {inserted}")
print(f"skipped (unresolved): {skipped}")
