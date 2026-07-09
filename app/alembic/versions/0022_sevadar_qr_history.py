"""Add sevadar.previous_qr_code — one-level revert for QR regenerate.

Revision ID: 0022_sevadar_qr_history
Revises: 0021_audit_permission
Create Date: 2026-07-09
"""

import sqlalchemy as sa
from alembic import op

revision = "0022_sevadar_qr_history"
down_revision = "0021_audit_permission"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sevadar", sa.Column("previous_qr_code", sa.String(64), nullable=True))


def downgrade() -> None:
    op.drop_column("sevadar", "previous_qr_code")
