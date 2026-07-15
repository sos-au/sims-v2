"""Migrate legacy sangat_family / sangat_family_member into family / family_member.

Matching pattern: legacy sangat_person (first_name, mobile) -> new member, identical to
migrate_availability.py and migrate_skills_certs.py.

Centre derivation: after inserting family_members, set each family.centre_id to the
most common centre_id among its member rows.

Idempotent — deletes both tables (family_member first due to FK) before re-inserting.

    docker compose exec -T -e PYTHONPATH=/app -w /app app python scripts/migrate_families.py
"""

import os
import sqlite3
import uuid
from collections import Counter

from sqlalchemy import text

from app.core.database import create_configured_engine

# ---------------------------------------------------------------------------
# Connections
# ---------------------------------------------------------------------------

lite = sqlite3.connect("/app/legacy_db.sqlite3")
lite.row_factory = sqlite3.Row
engine = create_configured_engine(os.environ["DB_URL"])

# ---------------------------------------------------------------------------
# 1. Build (first_name, mobile) -> new member_id map from MySQL
# ---------------------------------------------------------------------------

member_by_key: dict[tuple, str] = {}
member_centre: dict[str, str] = {}  # member_id -> centre_id

with engine.connect() as conn:
    for r in conn.execute(
        text("SELECT id, first_name, mobile, centre_id FROM member")
    ):
        key = (r.first_name, r.mobile)
        member_by_key[key] = r.id
        member_centre[r.id] = r.centre_id

print(f"new members loaded:       {len(member_by_key)}")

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
print(f"legacy family_members:    {len(family_member_rows)}")

# ---------------------------------------------------------------------------
# 3. Wipe existing data (idempotent) and re-insert
# ---------------------------------------------------------------------------

# Map legacy family_id -> new UUID
legacy_to_new_family: dict[str, str] = {}

# Track which member_ids we've placed (UNIQUE constraint on member_id)
placed_members: set[str] = set()

# Accumulate members per family to derive centre after insert
family_members_map: dict[str, list[str]] = {}  # new_family_id -> [member_ids]

families_inserted = 0
family_members_inserted = 0
unmatched_members = 0

with engine.begin() as conn:
    # Delete in FK-safe order
    conn.execute(text("DELETE FROM family_member"))
    conn.execute(text("DELETE FROM family"))

    # Insert families
    for row in family_rows:
        new_id = str(uuid.uuid4())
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
        family_members_map[new_id] = []

    # Insert family_members
    for row in family_member_rows:
        new_family_id = legacy_to_new_family.get(row["family_id"])
        if new_family_id is None:
            # Family wasn't in our list — shouldn't happen, but skip safely
            unmatched_members += 1
            continue

        member_id = member_by_key.get((row["first_name"], row["mobile"]))
        if member_id is None:
            unmatched_members += 1
            continue

        if member_id in placed_members:
            # UNIQUE constraint: one family per member — skip the duplicate
            continue

        placed_members.add(member_id)

        conn.execute(
            text(
                "INSERT INTO family_member "
                "(id, family_id, member_id, relationship, created_at, updated_at) "
                "VALUES (:id, :fid, :mid, NULL, NOW(), NOW())"
            ),
            {
                "id": str(uuid.uuid4()),
                "fid": new_family_id,
                "mid": member_id,
            },
        )
        family_members_inserted += 1
        family_members_map[new_family_id].append(member_id)

    # Update each family's centre_id to the most common member centre
    updated_centres = 0
    for new_family_id, member_ids in family_members_map.items():
        if not member_ids:
            continue

        centre_counts: Counter = Counter()
        for mid in member_ids:
            cid = member_centre.get(mid)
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
print(f"family_members inserted:  {family_members_inserted}")
print(f"unmatched/skipped:        {unmatched_members}")
print(f"families with centre set: {updated_centres}")
