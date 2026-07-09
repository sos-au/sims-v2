"""Add sevadar.induction_completed_at — when induction was completed.

Revision ID: 0023_induction_completed_at
Revises: 0022_sevadar_qr_history
Create Date: 2026-07-10
"""

import sqlalchemy as sa
from alembic import op

revision = "0023_induction_completed_at"
down_revision = "0022_sevadar_qr_history"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sevadar", sa.Column("induction_completed_at", sa.Date(), nullable=True))


def downgrade() -> None:
    op.drop_column("sevadar", "induction_completed_at")
