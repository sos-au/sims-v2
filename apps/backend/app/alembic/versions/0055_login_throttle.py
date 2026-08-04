"""Create durable login throttle table (Plan 16 Package 2).

Revision ID: 0055_login_throttle
Revises: 0054_mfa_factors
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0055_login_throttle"
down_revision = "0054_mfa_factors"
branch_labels = None
depends_on = None

C36 = sa.String(36)


def upgrade() -> None:
    op.create_table(
        "login_throttle",
        sa.Column("id", C36, primary_key=True),
        sa.Column("throttle_key", sa.String(320), nullable=False),
        sa.Column("username", sa.String(255), nullable=False),
        sa.Column("source_fingerprint", sa.String(64), nullable=False),
        sa.Column("window_started_at", sa.DateTime(), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("locked_until", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("created_by", C36, nullable=True),
        sa.Column("updated_by", C36, nullable=True),
        sa.UniqueConstraint("throttle_key", name="uq_login_throttle_key"),
    )
    op.create_index("ix_login_throttle_throttle_key", "login_throttle", ["throttle_key"])
    op.create_index("ix_login_throttle_username", "login_throttle", ["username"])


def downgrade() -> None:
    op.drop_index("ix_login_throttle_username", table_name="login_throttle")
    op.drop_index("ix_login_throttle_throttle_key", table_name="login_throttle")
    op.drop_table("login_throttle")
