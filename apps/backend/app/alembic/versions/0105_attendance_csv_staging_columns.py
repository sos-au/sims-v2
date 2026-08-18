"""Store all supplied attendance CSV columns on intake records."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0105_attendance_csv_staging_columns"
down_revision = "0104_attendance_intake_reconciliation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for column in (
        sa.Column("raw_centre_location", sa.String(length=100), nullable=True),
        sa.Column("raw_vaccination_status", sa.String(length=64), nullable=True),
        sa.Column("raw_visitor_status", sa.String(length=64), nullable=True),
        sa.Column("raw_company_name", sa.String(length=255), nullable=True),
        sa.Column("raw_signed_declaration", sa.String(length=32), nullable=True),
    ):
        op.add_column("attendance_intake_record", column)


def downgrade() -> None:
    for column in (
        "raw_signed_declaration",
        "raw_company_name",
        "raw_visitor_status",
        "raw_vaccination_status",
        "raw_centre_location",
    ):
        op.drop_column("attendance_intake_record", column)
