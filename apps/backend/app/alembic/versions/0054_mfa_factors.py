"""Create MFA factor and recovery-code tables (Plan 16 Package 1).

Revision ID: 0054_mfa_factors
Revises: 0053_utc_datetime_authority
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0054_mfa_factors"
down_revision = "0053_utc_datetime_authority"
branch_labels = None
depends_on = None

C36 = sa.String(36)


def upgrade() -> None:
    op.create_table(
        "mfa_factor",
        sa.Column("id", C36, primary_key=True),
        sa.Column("user_id", C36, sa.ForeignKey("user.id"), nullable=False),
        sa.Column("factor_type", sa.String(32), nullable=False),
        sa.Column("secret", sa.String(128), nullable=False),
        sa.Column("label", sa.String(100), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(), nullable=True),
        sa.Column("disabled_at", sa.DateTime(), nullable=True),
        sa.Column("last_counter", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("created_by", C36, nullable=True),
        sa.Column("updated_by", C36, nullable=True),
    )
    op.create_index("ix_mfa_factor_user_id", "mfa_factor", ["user_id"])

    op.create_table(
        "mfa_recovery_code",
        sa.Column("id", C36, primary_key=True),
        sa.Column("user_id", C36, sa.ForeignKey("user.id"), nullable=False),
        sa.Column("code_hash", sa.String(128), nullable=False),
        sa.Column("used_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("created_by", C36, nullable=True),
        sa.Column("updated_by", C36, nullable=True),
    )
    op.create_index("ix_mfa_recovery_code_user_id", "mfa_recovery_code", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_mfa_recovery_code_user_id", table_name="mfa_recovery_code")
    op.drop_table("mfa_recovery_code")
    op.drop_index("ix_mfa_factor_user_id", table_name="mfa_factor")
    op.drop_table("mfa_factor")
