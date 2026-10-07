"""Widen audit value columns to store full values.

Revision ID: 0135_widen_audit_value_columns
Revises: 0134_id_card_lifecycle
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from app.services.audit_append_only import create_append_only_triggers

revision = "0135_widen_audit_value_columns"
down_revision = "0134_id_card_lifecycle"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("audit_log", recreate="always") as batch_op:
        batch_op.alter_column(
            "old_value",
            existing_type=sa.String(length=500),
            type_=sa.Text(),
            existing_nullable=True,
        )
        batch_op.alter_column(
            "new_value",
            existing_type=sa.String(length=500),
            type_=sa.Text(),
            existing_nullable=True,
        )
    create_append_only_triggers(op.get_bind())


def downgrade() -> None:
    with op.batch_alter_table("audit_log", recreate="always") as batch_op:
        batch_op.alter_column(
            "old_value",
            existing_type=sa.Text(),
            type_=sa.String(length=500),
            existing_nullable=True,
        )
        batch_op.alter_column(
            "new_value",
            existing_type=sa.Text(),
            type_=sa.String(length=500),
            existing_nullable=True,
        )
    create_append_only_triggers(op.get_bind())
