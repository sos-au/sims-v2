"""Store approved non-person legacy configuration codes.

Revision ID: 0089_legacy_configuration_codes
Revises: 0088_id_card_template_permissions
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0089_legacy_configuration_codes"
down_revision = "0088_id_card_template_permissions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "legacy_configuration_code",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("field_name", sa.String(length=100), nullable=False),
        sa.Column("field_value", sa.String(length=100), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("effective_date", sa.Date(), nullable=True),
        sa.Column("effective_status", sa.String(length=20), nullable=True),
        sa.Column("long_description", sa.Text(), nullable=True),
        sa.Column("short_description", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "field_name",
            "field_value",
            "sequence",
            name="uq_legacy_configuration_code_key",
        ),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
    )
    op.create_index(
        "ix_legacy_configuration_code_field_name",
        "legacy_configuration_code",
        ["field_name"],
    )


def downgrade() -> None:
    op.drop_table("legacy_configuration_code")
