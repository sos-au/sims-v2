"""Add leave_planned to rotation_lead_feedback.

The lead feedback sheet has an "Any leave planned over next 6 months?" column;
store it as a nullable boolean alongside the other yes/no answers.

Revision ID: 0013_rotation_leave_planned
Revises: 0012_attendance_permissions
Create Date: 2026-06-08
"""

import sqlalchemy as sa
from alembic import op

revision = "0013_rotation_leave_planned"
down_revision = "0012_attendance_permissions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "rotation_lead_feedback",
        sa.Column("leave_planned", sa.Boolean(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("rotation_lead_feedback", "leave_planned")
