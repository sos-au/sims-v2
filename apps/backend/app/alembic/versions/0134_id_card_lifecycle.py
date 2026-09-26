"""Collapse card lifecycle statuses and archive removed event labels.

Revision ID: 0134_id_card_lifecycle
Revises: 0133_data_corrections
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0134_id_card_lifecycle"
down_revision = "0133_data_corrections"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    conn.execute(
        sa.text(
            """
            UPDATE id_card
            SET status = CASE status
                WHEN 'READY' THEN 'DRAFT'
                WHEN 'PRINT_FAILED' THEN 'DRAFT'
                WHEN 'DISTRIBUTION_PENDING' THEN 'PRINTED'
                WHEN 'REPLACED' THEN 'REVOKED'
                WHEN 'VOID' THEN 'REVOKED'
                ELSE status
            END
            WHERE status IN (
                'READY', 'PRINT_FAILED', 'DISTRIBUTION_PENDING', 'REPLACED', 'VOID'
            )
            """
        )
    )
    # Temporarily drop the append-only trigger so we can archive removed
    # event labels into COMMENT rows. Recreate it immediately after.
    conn.execute(
        sa.text('DROP TRIGGER IF EXISTS "trg_id_card_event_no_update"')
    )
    conn.execute(
        sa.text(
            """
            UPDATE id_card_event
            SET reason = CASE
                WHEN NULLIF(TRIM(COALESCE(reason, '')), '') IS NULL
                    THEN 'Archived ID-card event: ' || event_type
                ELSE 'Archived ID-card event: ' || event_type || ' — ' || reason
            END,
            event_type = 'COMMENT'
            WHERE event_type IN (
                'MARKED_READY', 'PRINT_FAILED', 'DISTRIBUTION_STARTED',
                'EXPIRED', 'VOIDED', 'REPLACED'
            )
            """
        )
    )
    conn.execute(
        sa.text(
            'CREATE TRIGGER IF NOT EXISTS "trg_id_card_event_no_update" '
            "BEFORE UPDATE ON id_card_event BEGIN "
            "SELECT RAISE(ABORT, 'id_card_event is append-only'); END"
        )
    )


def downgrade() -> None:
    # The removed distinctions cannot be inferred from the six-status model.
    # Normalised values remain valid to the previous application version.
    pass
