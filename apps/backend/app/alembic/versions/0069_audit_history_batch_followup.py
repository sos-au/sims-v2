"""Retain migration chain after immutable audit history convergence.

Revision ID: 0069_audit_history_batch_followup
Revises: 0068_audit_denial_coalesce
"""

from __future__ import annotations

revision = "0069_audit_history_batch_followup"
down_revision = "0068_audit_denial_coalesce"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 0058 converges rows before append-only triggers are installed. This
    # follow-up remains a no-op so later migrations never rewrite history.
    return


def downgrade() -> None:
    pass
