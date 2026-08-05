"""Move MFA throttling from sessions to user accounts.

Revision ID: 0063_user_mfa_throttle
Revises: 0062_invalidate_legacy_mfa_recovery_codes
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0063_user_mfa_throttle"
down_revision = "0062_invalidate_legacy_mfa_recovery_codes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "user",
        sa.Column("mfa_attempt_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("user", sa.Column("mfa_locked_until", sa.DateTime(), nullable=True))
    op.create_index("ix_user_mfa_locked_until", "user", ["mfa_locked_until"])


def downgrade() -> None:
    op.drop_index("ix_user_mfa_locked_until", table_name="user")
    op.drop_column("user", "mfa_locked_until")
    op.drop_column("user", "mfa_attempt_count")
