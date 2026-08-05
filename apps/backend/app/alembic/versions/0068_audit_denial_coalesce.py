"""Add atomic denial-evidence coalescing gate.

Revision ID: 0068_audit_denial_coalesce
Revises: 0067_audit_explorer_indexes
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0068_audit_denial_coalesce"
down_revision = "0067_audit_explorer_indexes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "audit_denial_coalesce",
        sa.Column("key", sa.String(length=255), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("key"),
    )
    op.create_index(
        "ix_audit_denial_coalesce_recorded_at",
        "audit_denial_coalesce",
        ["recorded_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_audit_denial_coalesce_recorded_at",
        table_name="audit_denial_coalesce",
    )
    op.drop_table("audit_denial_coalesce")
