"""Seed the suburb reference table from the legacy configmgmt_address list.

Idempotent — clears and re-inserts. Distinct on (name, state).
Run inside the app container:  python scripts/seed_suburbs.py
"""

import sqlite3

from sqlmodel import Session, text

from app.core.database import engine
from app.models.base import new_uuid

VALID_STATES = {"NSW", "VIC", "WA", "SA", "QLD", "ACT", "TAS", "NT"}

lite = sqlite3.connect("legacy_db.sqlite3")
rows = lite.execute(
    "SELECT suburb, state_id, pin FROM configmgmt_address "
    "WHERE suburb IS NOT NULL AND TRIM(suburb) <> '' AND state_id IS NOT NULL"
).fetchall()

seen: set[tuple[str, str]] = set()
seeded = 0
with Session(engine) as s:
    s.execute(text("DELETE FROM suburb"))
    for suburb, state, pin in rows:
        name = (suburb or "").strip()
        st = (state or "").strip().upper()
        if not name or st not in VALID_STATES:
            continue
        key = (name.lower(), st)
        if key in seen:
            continue
        seen.add(key)
        s.execute(
            text(
                "INSERT INTO suburb (id, name, state, postcode, created_at, updated_at) "
                "VALUES (:id, :name, :state, :pc, NOW(), NOW())"
            ),
            {"id": new_uuid(), "name": name, "state": st, "pc": (pin or None)},
        )
        seeded += 1
    s.commit()

print(f"seeded {seeded} suburbs")
