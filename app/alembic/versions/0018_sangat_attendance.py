"""Add sangat_attendance table.

Sangat attendance (aggregate congregation headcount, not per-person) is
recorded per Event — reusing the existing ``event``/``event_type`` tables
(0001_initial_schema), which already carry a "Regular Satsang {Centre}" row
per centre migrated from the legacy ``sevamgmt.Event`` table. Historical rows
are backfilled separately by scripts/migrate_sangat_attendance.py.

Revision ID: 0018_sangat_attendance
Revises: 0017_file_table
Create Date: 2026-07-05
"""

import sqlalchemy as sa
from alembic import op

revision = "0018_sangat_attendance"
down_revision = "0017_file_table"
branch_labels = None
depends_on = None

CHAR36 = sa.String(36)


def upgrade() -> None:
    op.create_table(
        "sangat_attendance",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("event_id", CHAR36, sa.ForeignKey("event.id"), nullable=False),
        sa.Column("attendance_date", sa.Date(), nullable=False),
        sa.Column("cars", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("adults_main_hall", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("adults_family_area", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("children_family_area", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("children_story_time", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("children_life_talk", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sangat_in_buses", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("comments", sa.String(250), nullable=True),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_sangat_attendance_event", "sangat_attendance", ["event_id"])
    op.create_index("ix_sangat_attendance_date", "sangat_attendance", ["attendance_date"])
    op.create_unique_constraint(
        "uq_sangat_attendance_event_date", "sangat_attendance", ["event_id", "attendance_date"]
    )


def downgrade() -> None:
    op.drop_table("sangat_attendance")
