"""Add indexes for bounded audit explorer filters and stable paging.

Revision ID: 0064_audit_explorer_indexes
Revises: 0063_user_mfa_throttle
"""

from __future__ import annotations

from alembic import op

revision = "0064_audit_explorer_indexes"
down_revision = "0063_user_mfa_throttle"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_audit_log_created_id",
        "audit_log",
        ["created_at", "id"],
    )
    op.create_index("ix_audit_log_action_created", "audit_log", ["action", "created_at"])
    op.create_index(
        "ix_audit_log_event_class_created",
        "audit_log",
        ["event_class", "created_at"],
    )
    op.create_index("ix_audit_log_source_created", "audit_log", ["source", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_audit_log_source_created", table_name="audit_log")
    op.drop_index("ix_audit_log_event_class_created", table_name="audit_log")
    op.drop_index("ix_audit_log_action_created", table_name="audit_log")
    op.drop_index("ix_audit_log_created_id", table_name="audit_log")
