"""Backfill orphan sangat people into one-person families (Decision 031).

Revision ID: 0064_family_owned_address
Revises: 0063_user_mfa_throttle
"""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from alembic import op
from sqlmodel import Session

revision = "0064_family_owned_address"
down_revision = "0063_user_mfa_throttle"
branch_labels = None
depends_on = None


def _trimmed(column: str) -> str:
    """Normalise common SQL whitespace before treating a value as present."""
    return (
        f"NULLIF(TRIM(REPLACE(REPLACE(REPLACE(COALESCE({column}, ''), CHAR(9), ' '), "
        f"CHAR(10), ' '), CHAR(13), ' ')), '')"
    )


def upgrade() -> None:
    conn = op.get_bind()
    orphans = (
        conn.execute(
            sa.text(
                f"""
            SELECT m.id, m.centre_id, m.created_by,
                   {_trimmed("a.suburb")} AS suburb,
                   {_trimmed("a.state")} AS state,
                   {_trimmed("a.postcode")} AS postcode
            FROM sangat m
            LEFT JOIN sangat_address a ON a.id = (
              SELECT candidate.id
              FROM sangat_address candidate
              WHERE candidate.sangat_id = m.id AND candidate.is_primary = 1
              ORDER BY
                CASE WHEN {_trimmed("candidate.suburb")} IS NOT NULL
                       OR {_trimmed("candidate.state")} IS NOT NULL
                       OR {_trimmed("candidate.postcode")} IS NOT NULL
                     THEN 0 ELSE 1 END,
                candidate.created_at, candidate.id
              LIMIT 1
            )
            WHERE m.deleted_at IS NULL
              AND NOT EXISTS (
                    SELECT 1 FROM family_sangat fm WHERE fm.sangat_id = m.id
              )
            ORDER BY m.id
            """
            )
        )
        .mappings()
        .all()
    )

    minted_families: list[tuple[str, str]] = []
    for row in orphans:
        family_id = str(uuid.uuid7())
        link_id = str(uuid.uuid7())
        suburb = row["suburb"]
        actor = row["created_by"]
        conn.execute(
            sa.text(
                """
                INSERT INTO family
                  (id, centre_id, suburb, state, postcode, created_by, created_at,
                   updated_by, updated_at)
                VALUES
                  (:id, :cid, :suburb, :state, :postcode, :uid, CURRENT_TIMESTAMP,
                   :uid, CURRENT_TIMESTAMP)
                """
            ),
            {
                "id": family_id,
                "cid": row["centre_id"],
                "suburb": suburb,
                "state": row["state"],
                "postcode": row["postcode"],
                "uid": actor,
            },
        )
        minted_families.append((family_id, row["centre_id"]))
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
            f"""
            UPDATE family
            SET suburb = (
              SELECT {_trimmed("candidate.suburb")}
              FROM family_sangat candidate_link
              JOIN sangat_address candidate ON candidate.sangat_id = candidate_link.sangat_id
              WHERE candidate_link.family_id = family.id AND candidate.is_primary = 1
              ORDER BY
                CASE WHEN {_trimmed("candidate.suburb")} IS NOT NULL
                       OR {_trimmed("candidate.state")} IS NOT NULL
                       OR {_trimmed("candidate.postcode")} IS NOT NULL
                     THEN 0 ELSE 1 END,
                candidate.created_at, candidate.id
              LIMIT 1
            )
            WHERE {_trimmed("suburb")} IS NULL
            """
        )
    )
    family_addresses = (
        conn.execute(
            sa.text(
                f"""
            SELECT f.id, {_trimmed("a.state")} AS state,
                   {_trimmed("a.postcode")} AS postcode
            FROM family f
            JOIN sangat_address a ON a.id = (
              SELECT candidate.id
              FROM family_sangat candidate_link
              JOIN sangat_address candidate ON candidate.sangat_id = candidate_link.sangat_id
              WHERE candidate_link.family_id = f.id AND candidate.is_primary = 1
              ORDER BY
                CASE WHEN {_trimmed("candidate.suburb")} IS NOT NULL
                       OR {_trimmed("candidate.state")} IS NOT NULL
                       OR {_trimmed("candidate.postcode")} IS NOT NULL
                     THEN 0 ELSE 1 END,
                candidate.created_at, candidate.id
              LIMIT 1
            )
            WHERE ({_trimmed("f.state")} IS NULL OR {_trimmed("f.postcode")} IS NULL)
            """
            )
        )
        .mappings()
        .all()
    )
    for row in family_addresses:
        conn.execute(
            sa.text(
                f"UPDATE family SET state = COALESCE({_trimmed('state')}, :state), "
                f"postcode = COALESCE({_trimmed('postcode')}, :postcode) WHERE id = :id"
            ),
            dict(row),
        )

    from app.services.identifiers import allocate_human_reference_for_request

    with Session(conn) as session:
        for family_id, centre_id in minted_families:
            allocate_human_reference_for_request(
                session,
                entity_type="family",
                entity_uuid=family_id,
                centre_id=centre_id,
                writer_id="migration:0064_family_owned_address",
            )
        session.flush()


def downgrade() -> None:
    # Non-destructive: keep minted families; operators may clean up manually.
    pass
