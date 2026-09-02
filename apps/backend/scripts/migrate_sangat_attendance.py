"""Migrate legacy Sangat_Attendance (aggregate headcounts) into sangat_attendance.

Legacy chain (all 348 rows resolve — confirmed exactly 4 events, one per centre):
  attandancemgmt_sangat_attendance.event_id
    -> sevamgmt_event (name "Regular Satsang {Centre}", centre_id)
    -> configmgmt_centre.centre_name
    -> new centre (matched by name)

Idempotent: preserves matching existing rows and aborts on conflicts.
Run in the app container:
  docker exec sims-backend-app-1 python -m scripts.migrate_sangat_attendance
"""

import sqlite3
from collections import Counter
from typing import Any

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlmodel import Session, text

from app.core.database import engine
from app.core.time import utc_now_naive
from app.models.base import new_uuid


def _build_rows(legacy_rows: list[Any], centre_map: dict[str, str]) -> list[dict[str, Any]]:
    unresolved_legacy_events = sorted(
        {r["event_id"] for r in legacy_rows if r["event_id"] not in centre_map}
    )
    if unresolved_legacy_events:
        raise SystemExit(f"Unresolved legacy event IDs, aborting: {unresolved_legacy_events}")

    rows = [
        {
            "id": new_uuid(),
            "centre_id": centre_map[r["event_id"]],
            "d": r["event_date"],
            "cars": r["cars"],
            "amh": r["adults_main_hall"],
            "afa": r["adults_family_area"],
            "cfa": r["children_family_area"],
            "cst": r["children_lwr_story_time"],
            "clt": r["children_life_talk"],
            "bus": r["sangat_in_buses"],
            "comments": r["comments"],
        }
        for r in legacy_rows
    ]
    keys = [(row["centre_id"], row["d"]) for row in rows]
    duplicate_keys = [key for key, count in Counter(keys).items() if count > 1]
    if duplicate_keys:
        raise SystemExit(f"Duplicate legacy centre/date rows, aborting: {duplicate_keys}")
    return rows


def _rows_to_insert(session: Session, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows_to_insert = []
    for row in rows:
        existing = session.execute(
            text(
                "SELECT id, cars, adults_main_hall, adults_family_area, "
                "children_family_area, children_story_time, children_life_talk, "
                "sangat_in_buses, comments FROM sangat_attendance "
                "WHERE centre_id = :centre_id AND attendance_date = :attendance_date"
            ),
            {"centre_id": row["centre_id"], "attendance_date": row["d"]},
        ).first()
        if existing is None:
            rows_to_insert.append(row)
            continue
        same_values = all(
            getattr(existing, field) == row[param]
            for field, param in (
                ("cars", "cars"),
                ("adults_main_hall", "amh"),
                ("adults_family_area", "afa"),
                ("children_family_area", "cfa"),
                ("children_story_time", "cst"),
                ("children_life_talk", "clt"),
                ("sangat_in_buses", "bus"),
                ("comments", "comments"),
            )
        )
        if not same_values:
            raise SystemExit(
                "Existing Sangat attendance differs from legacy row, aborting: "
                f"centre={row['centre_id']} date={row['d']}"
            )
    return rows_to_insert


def _is_at_or_after(scripts: ScriptDirectory, current_revision: str, required: str) -> bool:
    pending = [current_revision]
    visited: set[str] = set()
    while pending:
        revision_id = pending.pop()
        if revision_id in visited:
            continue
        visited.add(revision_id)
        revision = scripts.get_revision(revision_id)
        if revision is None:
            continue
        if revision.revision == required:
            return True
        down_revision = revision.down_revision
        if isinstance(down_revision, tuple):
            pending.extend(down_revision)
        elif down_revision:
            pending.append(down_revision)
    return False


def _insert_rows(session: Session, rows: list[dict[str, Any]]) -> None:
    now = utc_now_naive()
    session.execute(
        text(
            "INSERT INTO sangat_attendance "
            "(id, centre_id, attendance_date, cars, adults_main_hall, adults_family_area, "
            "children_family_area, children_story_time, children_life_talk, "
            "sangat_in_buses, comments, created_at, updated_at) "
            "VALUES (:id, :centre_id, :d, :cars, :amh, :afa, :cfa, :cst, :clt, :bus, "
            ":comments, :now, :now)"
        ),
        [{**row, "now": now} for row in rows],
    )


def main() -> None:
    lite = sqlite3.connect("legacy_db.sqlite3")
    lite.row_factory = sqlite3.Row
    legacy_events = {
        r["id"]: (r["centre_name"], r["name"])
        for r in lite.execute(
            "SELECT e.id, e.name, cc.centre_name FROM sevamgmt_event e "
            "JOIN configmgmt_centre cc ON cc.centre_id = e.centre_id "
            "WHERE e.id IN (SELECT DISTINCT event_id FROM attandancemgmt_sangat_attendance)"
        )
    }
    legacy_rows = list(lite.execute("SELECT * FROM attandancemgmt_sangat_attendance"))

    with Session(engine) as s:
        config = Config("alembic.ini")
        scripts = ScriptDirectory.from_config(config)
        current_revision = s.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        if not _is_at_or_after(scripts, current_revision, "0094_sangat_attendance_drop_event"):
            raise SystemExit("Sangat attendance import requires migration 0094 or a later revision")

        centre_rows = s.execute(text("SELECT id, name AS centre_name FROM centre")).all()
        centre_counts = Counter(row.centre_name for row in centre_rows)
        ambiguous_centres = sorted(name for name, count in centre_counts.items() if count > 1)
        if ambiguous_centres:
            raise SystemExit(f"Ambiguous centre names, aborting: {ambiguous_centres}")
        new_centre_by_name = {row.centre_name: row.id for row in centre_rows}

        centre_map = {}
        unresolved_legacy_centres = []
        for legacy_id, (centre_name, event_name) in legacy_events.items():
            new_id = new_centre_by_name.get(centre_name)
            if new_id is None:
                unresolved_legacy_centres.append((legacy_id, centre_name, event_name))
            else:
                centre_map[legacy_id] = new_id

        if unresolved_legacy_centres:
            raise SystemExit(f"Unresolved legacy centres, aborting: {unresolved_legacy_centres}")

        rows = _build_rows(legacy_rows, centre_map)
        rows_to_insert = _rows_to_insert(s, rows)
        _insert_rows(s, rows_to_insert)
        s.commit()

    print(f"sangat_attendance migrated: {len(rows)}")


if __name__ == "__main__":
    main()
