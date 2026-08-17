"""Retire profile photos that are not owned by active Sevadars."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0100_retire_non_sevadar_photos"
down_revision = "0099_family_phone_tree"
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()
    connection.execute(
        sa.text(
            """
        UPDATE sangat
        SET photo_file_id = NULL, updated_at = CURRENT_TIMESTAMP
        WHERE photo_file_id IS NOT NULL
          AND (
              deleted_at IS NOT NULL
              OR NOT EXISTS (
              SELECT 1 FROM sevadar s
              WHERE s.sangat_id = sangat.id
                AND s.deleted_at IS NULL
              )
          )
        """
        )
    )
    connection.execute(
        sa.text(
            """
        UPDATE file
        SET deleted_at = CURRENT_TIMESTAMP
        WHERE entity_type = 'sangat'
          AND document_type LIKE 'profile_photo%'
          AND deleted_at IS NULL
          AND NOT EXISTS (
              SELECT 1
              FROM sangat m
              JOIN sevadar s ON s.sangat_id = m.id AND s.deleted_at IS NULL
              WHERE m.id = file.entity_id AND m.deleted_at IS NULL
                AND (m.photo_file_id = file.id OR m.photo_file_id = file.source_file_id)
          )
        """
        )
    )


def downgrade() -> None:
    # Retired photo pointers and file history must not be restored automatically.
    pass
