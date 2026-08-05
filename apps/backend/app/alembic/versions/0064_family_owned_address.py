"""Backfill orphan sangat people into one-person families (Decision 031).

Revision ID: 0064_family_owned_address
Revises: 0063_user_mfa_throttle
"""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from alembic import op

revision = "0064_family_owned_address"
down_revision = "0063_user_mfa_throttle"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    orphans = (
        conn.execute(
            sa.text(
                """
            SELECT m.id, m.centre_id, m.created_by,
                   (
                     SELECT a.suburb FROM sangat_address a
                     WHERE a.sangat_id = m.id AND a.is_primary = 1
                     ORDER BY a.created_at
                     LIMIT 1
                   ) AS suburb
            FROM sangat m
            WHERE m.deleted_at IS NULL
              AND NOT EXISTS (
                    SELECT 1 FROM family_sangat fm WHERE fm.sangat_id = m.id
              )
            """
            )
        )
        .mappings()
        .all()
    )

    for row in orphans:
        family_id = str(uuid.uuid7())
        link_id = str(uuid.uuid7())
        suburb = row["suburb"]
        actor = row["created_by"]
        conn.execute(
            sa.text(
                """
                INSERT INTO family
                  (id, centre_id, suburb, created_by, created_at, updated_by, updated_at)
                VALUES
                  (:id, :cid, :suburb, :uid, CURRENT_TIMESTAMP, :uid, CURRENT_TIMESTAMP)
                """
            ),
            {
                "id": family_id,
                "cid": row["centre_id"],
                "suburb": suburb,
                "uid": actor,
            },
        )
        conn.execute(
            sa.text(
                """
                INSERT INTO family_sangat
                  (id, family_id, sangat_id, created_by, created_at, updated_by, updated_at)
                VALUES
                  (:id, :fid, :sid, :uid, CURRENT_TIMESTAMP, :uid, CURRENT_TIMESTAMP)
                """
            ),
            {
                "id": link_id,
                "fid": family_id,
                "sid": row["id"],
                "uid": actor,
            },
        )

    # Prefer family suburb when family.suburb is null but person address has one.
    conn.execute(
        sa.text(
            """
            UPDATE family
            SET suburb = (
              SELECT a.suburb
              FROM family_sangat fm
              JOIN sangat_address a ON a.sangat_id = fm.sangat_id AND a.is_primary = 1
              WHERE fm.family_id = family.id
                AND a.suburb IS NOT NULL
                AND TRIM(a.suburb) != ''
              ORDER BY a.created_at
              LIMIT 1
            )
            WHERE (suburb IS NULL OR TRIM(suburb) = '')
            """
        )
    )


def downgrade() -> None:
    # Non-destructive: keep minted families; operators may clean up manually.
    pass
