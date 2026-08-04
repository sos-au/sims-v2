"""Add sevadar_availability table (weekday-level).

Revision ID: 0002_sevadar_availability
Revises: 0001_initial_schema
Create Date: 2026-06-06

ARCHIVE EVIDENCE (Decision 028 / Plan 24): created the table later retired from
operational scope. Do not use this revision to justify new availability writers.
"""

import sqlalchemy as sa
from alembic import op

revision = "0002_sevadar_availability"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None

CHAR36 = sa.String(36)


def upgrade() -> None:
    op.create_table(
        "sevadar_availability",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("sevadar_id", CHAR36, sa.ForeignKey("sevadar.id"), nullable=False),
        sa.Column(
            "weekday",
            sa.Enum("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN", name="weekday"),
            nullable=False,
        ),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("sevadar_id", "weekday", name="uq_sevadar_weekday"),
    )
    op.create_index("ix_sevadar_availability_sevadar_id", "sevadar_availability", ["sevadar_id"])


def downgrade() -> None:
    op.drop_index("ix_sevadar_availability_sevadar_id", table_name="sevadar_availability")
    op.drop_table("sevadar_availability")
