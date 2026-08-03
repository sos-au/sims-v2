"""Backfill sangat.email from the legacy Sevadar.email field.

In the legacy schema email lived on sevamgmt_sevadar, not sangat_person, so the
original migration (sangat <- sangat_person) left sangat.email empty. This
matches each legacy sevadar's email to the new sangat person by (first_name, mobile)
and fills it in. Safe to re-run; only fills empty emails.

    docker compose exec -T -e PYTHONPATH=/app -w /app app python scripts/backfill_email.py
"""

import os
import sqlite3

from sqlalchemy import text

from app.core.database import create_configured_engine

lite = sqlite3.connect("/app/legacy_db.sqlite3")
lite.row_factory = sqlite3.Row
engine = create_configured_engine(os.environ["DB_URL"])

rows = lite.execute(
    """
    SELECT p.first_name AS first_name, p.mobile AS mobile, sv.email AS email
    FROM sevamgmt_sevadar sv
    JOIN sangat_person p ON p.id = sv.person_id
    WHERE sv.email IS NOT NULL AND TRIM(sv.email) <> ''
    """
).fetchall()

updated = 0
skipped = 0
with engine.begin() as conn:
    for r in rows:
        email = r["email"].strip()
        if r["mobile"]:
            res = conn.execute(
                text(
                    "UPDATE sangat SET email = :e "
                    "WHERE first_name = :f AND mobile = :m "
                    "AND (email IS NULL OR email = '')"
                ),
                {"e": email, "f": r["first_name"], "m": r["mobile"]},
            )
        else:
            res = conn.execute(
                text(
                    "UPDATE sangat SET email = :e "
                    "WHERE first_name = :f AND (mobile IS NULL OR mobile = '') "
                    "AND (email IS NULL OR email = '')"
                ),
                {"e": email, "f": r["first_name"]},
            )
        if res.rowcount:
            updated += res.rowcount
        else:
            skipped += 1

lite.close()
print(f"legacy sevadar emails: {len(rows)}")
print(f"sangat people updated:  {updated}")
print(f"unmatched/skipped:     {skipped}")
