"""Correct family ownership and backfill family address data.

Revision ID: 0133_data_corrections
Revises: 0132_suburb_manage_permission
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlmodel import Session

from app.models.base import new_uuid
from app.services.identifiers import (
    acquire_writer_lease,
    allocate_human_reference,
    release_writer_lease,
)

revision = "0133_data_corrections"
down_revision = "0132_suburb_manage_permission"
branch_labels = None
depends_on = None


def _trimmed(column: str) -> str:
    """Normalise common SQL whitespace before treating a value as present."""
    return (
        f"NULLIF(TRIM(REPLACE(REPLACE(REPLACE(COALESCE({column}, ''), CHAR(9), ' '), "
        f"CHAR(10), ' '), CHAR(13), ' ')), '')"
    )


def _create_orphan_families(conn: sa.Connection) -> list[tuple[str, str, str | None]]:
    rows = (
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
                WHERE NOT EXISTS (
                    SELECT 1 FROM family_sangat fm WHERE fm.sangat_id = m.id
                )
                ORDER BY m.id
                """
            )
        )
        .mappings()
        .all()
    )

    minted: list[tuple[str, str, str | None]] = []
    for row in rows:
        family_id = new_uuid()
        actor = row["created_by"]
        conn.execute(
            sa.text(
                """
                INSERT INTO family
                  (id, centre_id, suburb, state, postcode, created_by, created_at,
                   updated_by, updated_at)
                VALUES
                  (:id, :centre_id, :suburb, :state, :postcode, :created_by,
                   CURRENT_TIMESTAMP, :updated_by, CURRENT_TIMESTAMP)
                """
            ),
            {
                "id": family_id,
                "centre_id": row["centre_id"],
                "suburb": row["suburb"],
                "state": row["state"],
                "postcode": row["postcode"],
                "created_by": actor,
                "updated_by": actor,
            },
        )
        conn.execute(
            sa.text(
                """
                INSERT INTO family_sangat
                  (id, family_id, sangat_id, created_by, created_at,
                   updated_by, updated_at)
                VALUES
                  (:id, :family_id, :sangat_id, :created_by, CURRENT_TIMESTAMP,
                   :updated_by, CURRENT_TIMESTAMP)
                """
            ),
            {
                "id": new_uuid(),
                "family_id": family_id,
                "sangat_id": row["id"],
                "created_by": actor,
                "updated_by": actor,
            },
        )
        minted.append((family_id, row["centre_id"], actor))
    return minted


def _allocate_family_references(
    conn: sa.Connection,
    minted: list[tuple[str, str, str | None]],
) -> None:
    if not minted:
        return

    by_centre: defaultdict[str, list[tuple[str, str | None]]] = defaultdict(list)
    for family_id, centre_id, actor in minted:
        by_centre[centre_id].append((family_id, actor))

    with Session(conn) as session:
        for centre_id, families in by_centre.items():
            lease = acquire_writer_lease(
                session,
                centre_id=centre_id,
                entity_type="family",
                writer_id="migration:0133_data_corrections",
                lease_seconds=300,
            )
            try:
                for family_id, actor in families:
                    allocate_human_reference(
                        session,
                        entity_type="family",
                        entity_uuid=family_id,
                        centre_id=centre_id,
                        lease=lease,
                        provenance={"source": "migration", "migration": revision},
                        created_by=actor,
                    )
            finally:
                release_writer_lease(session, lease)
        session.flush()


def _backfill_family_addresses(conn: sa.Connection) -> None:
    rows = (
        conn.execute(
            sa.text(
                f"""
                SELECT f.id,
                       {_trimmed("f.suburb")} AS family_suburb,
                       {_trimmed("f.state")} AS family_state,
                       {_trimmed("f.postcode")} AS family_postcode,
                       {_trimmed("a.suburb")} AS suburb,
                       {_trimmed("a.state")} AS state,
                       {_trimmed("a.postcode")} AS postcode
                FROM family f
                JOIN sangat_address a ON a.id = (
                  SELECT candidate.id
                  FROM family_sangat candidate_link
                  JOIN sangat_address candidate
                    ON candidate.sangat_id = candidate_link.sangat_id
                  WHERE candidate_link.family_id = f.id
                    AND candidate.is_primary = 1
                  ORDER BY
                    CASE WHEN {_trimmed("candidate.suburb")} IS NOT NULL
                           OR {_trimmed("candidate.state")} IS NOT NULL
                           OR {_trimmed("candidate.postcode")} IS NOT NULL
                         THEN 0 ELSE 1 END,
                    candidate.created_at, candidate.id
                  LIMIT 1
                )
                WHERE {_trimmed("f.suburb")} IS NULL
                   OR {_trimmed("f.state")} IS NULL
                   OR {_trimmed("f.postcode")} IS NULL
                ORDER BY f.id
                """
            )
        )
        .mappings()
        .all()
    )

    for row in rows:
        updates: dict[str, Any] = {}
        for field in ("suburb", "state", "postcode"):
            if row[f"family_{field}"] is None and row[field] is not None:
                updates[field] = row[field]
        if updates:
            updates["id"] = row["id"]
            assignments = ", ".join(f"{field} = :{field}" for field in updates if field != "id")
            conn.execute(sa.text(f"UPDATE family SET {assignments} WHERE id = :id"), updates)


def _run_corrections(conn: sa.Connection) -> None:
    minted = _create_orphan_families(conn)
    _allocate_family_references(conn, minted)
    _backfill_family_addresses(conn)


def upgrade() -> None:
    _run_corrections(op.get_bind())


def downgrade() -> None:
    # Non-destructive: keep corrected family ownership and address data.
    pass
