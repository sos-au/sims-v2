"""Invalidate recovery codes created before keyed hashing was introduced.

Revision ID: 0062_invalidate_legacy_mfa_recovery_codes
Revises: 0061_protected_export_permissions
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0062_invalidate_legacy_mfa_recovery_codes"
down_revision = "0061_protected_export_permissions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        sa.text("UPDATE mfa_recovery_code SET used_at = CURRENT_TIMESTAMP WHERE used_at IS NULL")
    )


def downgrade() -> None:
    # Plain recovery hashes cannot be safely restored after invalidation.
    pass
