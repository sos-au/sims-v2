"""Add restricted local-password-change sessions."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0127_restricted_auth_sessions"
down_revision = "0126_migration_provenance"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "auth_session",
        sa.Column("restricted", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("auth_session", "restricted")
