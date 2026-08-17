"""Migrate legacy sangat_family / sangat_family_member into family / family_sangat.

Matching pattern: legacy sangat_person (first_name, mobile) -> new sangat, identical to
migrate_availability.py and migrate_certificates.py.

Centre derivation: after inserting family_sangats, set each family.centre_id to the
most common centre_id among its sangat rows.

Idempotent — deletes both tables (family_sangat first due to FK) before re-inserting.

    docker compose exec -T -e PYTHONPATH=/app -w /app app python scripts/migrate_families.py
"""

import os
import sqlite3
from collections import Counter

from sqlalchemy import text

from app.core.database import create_configured_engine
from app.models.base import new_uuid

# ---------------------------------------------------------------------------
# Connections
# ---------------------------------------------------------------------------

lite = sqlite3.connect("/app/legacy_db.sqlite3")
lite.row_factory = sqlite3.Row
engine = create_configured_engine(os.environ["DB_URL"])

# ---------------------------------------------------------------------------
# 1. Build (first_name, mobile) -> new sangat_id map from MySQL
# ---------------------------------------------------------------------------

sangat_by_key: dict[tuple, str] = {}
sangat_centre: dict[str, str] = {}  # sangat_id -> centre_id

with engine.connect() as conn:
    for r in conn.execute(text("SELECT id, first_name, mobile, centre_id FROM sangat")):
        key = (r.first_name, r.mobile)
        sangat_by_key[key] = r.id
        sangat_centre[r.id] = r.centre_id

print(f"new sangat people loaded: {len(sangat_by_key)}")

# ---------------------------------------------------------------------------
# 2. Load legacy data from SQLite
# ---------------------------------------------------------------------------

family_rows = lite.execute(
    """
    SELECT f.family_id, a.suburb, a.state_id, a.pin, f.comments
    FROM sangat_family f
    JOIN configmgmt_address a ON a.address_id = f.address_id
    """
).fetchall()

family_member_rows = lite.execute(
    """
    SELECT fm.family_id, p.first_name, p.mobile
    FROM sangat_family_member fm
    JOIN sangat_person p ON p.id = fm.sangat_member_id
    """
).fetchall()

lite.close()

print(f"legacy families:          {len(family_rows)}")
print(f"legacy family_sangats:    {len(family_member_rows)}")

# ---------------------------------------------------------------------------
# 3. Wipe existing data (idempotent) and re-insert
# ---------------------------------------------------------------------------

# Map legacy family_id -> new UUID
legacy_to_new_family: dict[str, str] = {}

# Track which sangat_ids we've placed (UNIQUE constraint on sangat_id)
placed_sangats: set[str] = set()

# Accumulate sangats per family to derive centre after insert
family_sangats_map: dict[str, list[str]] = {}  # new_family_id -> [sangat_ids]

families_inserted = 0
family_sangats_inserted = 0
unmatched_sangats = 0

with engine.begin() as conn:
    # Delete in FK-safe order
    conn.execute(text("DELETE FROM family_sangat"))
    conn.execute(text("DELETE FROM family"))

    # Insert families
    for row in family_rows:
        new_id = new_uuid()
        legacy_to_new_family[row["family_id"]] = new_id

        suburb = row["suburb"] or None
        state = row["state_id"] or None
        postcode = row["pin"] or None
        comments = row["comments"]
        if comments is not None:
            comments = comments.strip() or None

        conn.execute(
            text(
                "INSERT INTO family "
                "(id, suburb, state, postcode, comments, created_at, updated_at) "
                "VALUES (:id, :suburb, :state, :postcode, :comments, NOW(), NOW())"
            ),
            {
                "id": new_id,
                "suburb": suburb,
                "state": state,
                "postcode": postcode,
                "comments": comments,
            },
        )
        families_inserted += 1
        family_sangats_map[new_id] = []

    # Insert family_sangats
    for row in family_member_rows:
        new_family_id = legacy_to_new_family.get(row["family_id"])
        if new_family_id is None:
            # Family wasn't in our list — shouldn't happen, but skip safely
            unmatched_sangats += 1
            continue

        sangat_id = sangat_by_key.get((row["first_name"], row["mobile"]))
        if sangat_id is None:
            unmatched_sangats += 1
            continue

        if sangat_id in placed_sangats:
            # UNIQUE constraint: one family per sangat person, skip duplicate
            continue

        placed_sangats.add(sangat_id)

        conn.execute(
            text(
                "INSERT INTO family_sangat "
                "(id, family_id, sangat_id, relationship, created_at, updated_at) "
                "VALUES (:id, :fid, :sid, NULL, NOW(), NOW())"
            ),
            {
                "id": new_uuid(),
                "fid": new_family_id,
                "sid": sangat_id,
            },
        )
        family_sangats_inserted += 1
        family_sangats_map[new_family_id].append(sangat_id)

    # Update each family's centre_id to the most common sangat centre
    updated_centres = 0
    for new_family_id, sangat_ids in family_sangats_map.items():
        if not sangat_ids:
            continue

        centre_counts: Counter = Counter()
        for sid in sangat_ids:
            cid = sangat_centre.get(sid)
            if cid:
                centre_counts[cid] += 1

        if not centre_counts:
            continue

        dominant_centre = centre_counts.most_common(1)[0][0]
        conn.execute(
            text("UPDATE family SET centre_id = :cid WHERE id = :fid"),
            {"cid": dominant_centre, "fid": new_family_id},
        )
        updated_centres += 1

print()
print(f"families inserted:        {families_inserted}")
print(f"family_sangats inserted:  {family_sangats_inserted}")
print(f"unmatched/skipped:        {unmatched_sangats}")
print(f"families with centre set: {updated_centres}")
