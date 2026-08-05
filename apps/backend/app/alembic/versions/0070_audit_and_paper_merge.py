"""Merge Plan 10 audit and Plan 08 paper-print migration heads.

Revision ID: 0070_audit_and_paper_merge
Revises: 0069_audit_history_batch_followup, 0067_id_card_paper_print
"""

from __future__ import annotations

revision = "0070_audit_and_paper_merge"
down_revision = ("0069_audit_history_batch_followup", "0067_id_card_paper_print")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
