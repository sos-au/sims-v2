"""Add sevadar_attendance table (attendance linked to the sevadar, not a seva).

Legacy attendance (attandancemgmt_attendance, 122k rows) hung off seva_id; this
relinks each record to the sevadar. Migrated by scripts/migrate_attendance.py.

Revision ID: 0011_sevadar_attendance
Revises: 0010_emergency_contact
Create Date: 2026-06-08
"""

import sqlalchemy as sa
from alembic import op

revision = "0011_sevadar_attendance"
down_revision = "0010_emergency_contact"
branch_labels = None
depends_on = None

CHAR36 = sa.String(36)


def upgrade() -> None:
    op.create_table(
        "sevadar_attendance",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("sevadar_id", CHAR36, sa.ForeignKey("sevadar.id"), nullable=False),
        sa.Column("seva_area_id", CHAR36, sa.ForeignKey("seva_area.id"), nullable=True),
        sa.Column("scheduled_time", sa.DateTime(), nullable=True),
        sa.Column("start_time", sa.DateTime(), nullable=True),
        sa.Column("end_time", sa.DateTime(), nullable=True),
        sa.Column(
            "source",
            sa.Enum("MANUAL", "QR", "LEGACY", name="attendancesource"),
            nullable=False,
            server_default="MANUAL",
        ),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_sevadar_attendance_sevadar", "sevadar_attendance", ["sevadar_id"])
    op.create_index("ix_sevadar_attendance_start", "sevadar_attendance", ["start_time"])


def downgrade() -> None:
    op.drop_table("sevadar_attendance")
