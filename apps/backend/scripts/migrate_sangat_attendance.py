"""Migrate legacy Sangat_Attendance (aggregate headcounts) into sangat_attendance.

Legacy chain (all 348 rows resolve — confirmed exactly 4 events, one per centre):
  attandancemgmt_sangat_attendance.event_id
    -> sevamgmt_event (name "Regular Satsang {Centre}", centre_id)
    -> configmgmt_centre.centre_name
    -> new centre (matched by name)
    -> new event, matched by (centre_id, name == "Regular Satsang {Centre}")
      (already ported into the `event` table by migrate_legacy.py)

Idempotent: clears existing sangat_attendance rows for the 4 matched events
first. Run in the app container:
  docker exec sims-backend-app-1 python -m scripts.migrate_sangat_attendance
"""

import sqlite3

from sqlmodel import Session, text

from app.core.database import engine
from app.models.base import new_uuid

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

with Session(engine) as s:
    # new event lookup by (centre name, event name)
    new_event_by_key = {
        (r.centre_name, r.event_name): r.id
        for r in s.execute(
            text(
                "SELECT e.id, e.name AS event_name, c.name AS centre_name "
                "FROM event e JOIN centre c ON c.id = e.centre_id"
            )
        )
    }

    event_map = {}
    unresolved_legacy_events = []
    for legacy_id, (centre_name, event_name) in legacy_events.items():
        new_id = new_event_by_key.get((centre_name, event_name))
        if new_id is None:
            unresolved_legacy_events.append((legacy_id, centre_name, event_name))
        else:
            event_map[legacy_id] = new_id

    if unresolved_legacy_events:
        raise SystemExit(f"Unresolved legacy events, aborting: {unresolved_legacy_events}")

    s.execute(
        text("DELETE FROM sangat_attendance WHERE event_id IN :ids").bindparams(
            ids=tuple(event_map.values())
        )
    )
    s.commit()

    ins = text(
        "INSERT INTO sangat_attendance "
        "(id, event_id, attendance_date, cars, adults_main_hall, adults_family_area, "
        "children_family_area, children_story_time, children_life_talk, sangat_in_buses, "
        "comments, created_at, updated_at) "
        "VALUES (:id, :event_id, :d, :cars, :amh, :afa, :cfa, :cst, :clt, :bus, "
        ":comments, NOW(), NOW())"
    )
    rows = [
        {
            "id": new_uuid(),
            "event_id": event_map[r["event_id"]],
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
        for r in lite.execute("SELECT * FROM attandancemgmt_sangat_attendance")
    ]
    s.execute(ins, rows)
    s.commit()

print(f"sangat_attendance migrated: {len(rows)}")
