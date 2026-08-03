"""Migrate legacy weekday availability into sevadar_availability.

Legacy sevamgmt_sevadar_availability is (sevadar, weekday, seva_type); we collapse
to distinct (sevadar, weekday). Legacy sevadar -> new sevadar is matched via
person (first_name, mobile) -> sangat -> sevadar. Safe to re-run (wipes first).

    docker compose exec -T -e PYTHONPATH=/app -w /app app python scripts/migrate_availability.py
"""

import os
import sqlite3

from sqlalchemy import text

from app.core.database import create_configured_engine
from app.models.base import new_uuid

WEEKDAYS = {"MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"}

lite = sqlite3.connect("/app/legacy_db.sqlite3")
lite.row_factory = sqlite3.Row
engine = create_configured_engine(os.environ["DB_URL"])

# Map (first_name, mobile) -> new sevadar id
sevadar_by_key: dict[tuple, str] = {}
with engine.connect() as conn:
    for r in conn.execute(
        text(
            "SELECT sv.id AS sid, m.first_name AS fn, m.mobile AS mob "
            "FROM sevadar sv JOIN sangat m ON m.id = sv.sangat_id"
        )
    ):
        sevadar_by_key[(r.fn, r.mob)] = r.sid

# Legacy availability joined to person for matching
rows = lite.execute(
    """
    SELECT DISTINCT p.first_name AS first_name, p.mobile AS mobile, a.weekday_id AS weekday
    FROM sevamgmt_sevadar_availability a
    JOIN sevamgmt_sevadar sv ON sv.id = a.sevadar_id
    JOIN sangat_person p ON p.id = sv.person_id
    """
).fetchall()

inserted = 0
unmatched = 0
seen: set[tuple] = set()
with engine.begin() as conn:
    conn.execute(text("DELETE FROM sevadar_availability"))
    for r in rows:
        wd = (r["weekday"] or "").upper()
        if wd not in WEEKDAYS:
            continue
        sid = sevadar_by_key.get((r["first_name"], r["mobile"]))
        if not sid:
            unmatched += 1
            continue
        key = (sid, wd)
        if key in seen:
            continue
        seen.add(key)
        conn.execute(
            text(
                "INSERT INTO sevadar_availability "
                "(id, sevadar_id, weekday, created_at, updated_at) "
                "VALUES (:id, :sid, :wd, NOW(), NOW())"
            ),
            {"id": new_uuid(), "sid": sid, "wd": wd},
        )
        inserted += 1

lite.close()
print(f"legacy availability rows: {len(rows)}")
print(f"inserted:                 {inserted}")
print(f"unmatched sevadars:       {unmatched}")
