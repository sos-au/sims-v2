"""Add generated attendance day key and composite lookup index.

Revision ID: 0035_attendance_day_index
Revises: 0034_identifier_aliases
"""

import sqlalchemy as sa
from alembic import op

revision = "0035_attendance_day_index"
down_revision = "0034_identifier_aliases"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sevadar_attendance",
        sa.Column(
            "attendance_day",
            sa.Date(),
            sa.Computed("DATE(start_time)", persisted=False),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_sevadar_attendance_sevadar_day",
        "sevadar_attendance",
        ["sevadar_id", "attendance_day"],
    )
    op.create_index(
        "ix_sevadar_attendance_day_sevadar",
        "sevadar_attendance",
        ["attendance_day", "sevadar_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_sevadar_attendance_day_sevadar", table_name="sevadar_attendance")
    op.drop_index("ix_sevadar_attendance_sevadar_day", table_name="sevadar_attendance")
    op.drop_column("sevadar_attendance", "attendance_day")
