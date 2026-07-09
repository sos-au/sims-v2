"""Add sevadar.legacy_sevadar_id — the old Django numeric sevadar id.

Backfilled separately by scripts/backfill_legacy_sevadar_id.py (decoded out of
the migrated qr_code values, which encode "{legacy_id}:{timestamp}").

Revision ID: 0024_legacy_sevadar_id
Revises: 0023_induction_completed_at
Create Date: 2026-07-10
"""

import sqlalchemy as sa
from alembic import op

revision = "0024_legacy_sevadar_id"
down_revision = "0023_induction_completed_at"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sevadar", sa.Column("legacy_sevadar_id", sa.Integer(), nullable=True))
    op.create_index("ix_sevadar_legacy_id", "sevadar", ["legacy_sevadar_id"])


def downgrade() -> None:
    op.drop_index("ix_sevadar_legacy_id", "sevadar")
    op.drop_column("sevadar", "legacy_sevadar_id")
