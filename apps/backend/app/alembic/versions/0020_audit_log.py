"""Add audit_log table — generic append-only change history.

Revision ID: 0020_audit_log
Revises: 0019_sangat_attendance_perms
Create Date: 2026-07-09
"""

import sqlalchemy as sa
from alembic import op

revision = "0020_audit_log"
down_revision = "0019_sangat_attendance_perms"
branch_labels = None
depends_on = None

CHAR36 = sa.String(36)


def upgrade() -> None:
    op.create_table(
        "audit_log",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("entity_type", sa.String(40), nullable=False),
        sa.Column("entity_id", CHAR36, nullable=False),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("field", sa.String(60), nullable=True),
        sa.Column("old_value", sa.String(500), nullable=True),
        sa.Column("new_value", sa.String(500), nullable=True),
        sa.Column("centre_id", CHAR36, sa.ForeignKey("centre.id"), nullable=True),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_audit_log_entity", "audit_log", ["entity_type", "entity_id"])
    op.create_index("ix_audit_log_created_at", "audit_log", ["created_at"])
    op.create_index("ix_audit_log_centre", "audit_log", ["centre_id"])


def downgrade() -> None:
    op.drop_table("audit_log")
