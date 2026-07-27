"""add planned_leave_6m to waitlist_entry

Revision ID: 0015_waitlist_planned_leave
Revises: 0014_proposal_role
"""

import sqlalchemy as sa
from alembic import op

revision = "0015_waitlist_planned_leave"
down_revision = "0014_proposal_role"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "waitlist_entry",
        sa.Column("planned_leave_6m", sa.Boolean(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("waitlist_entry", "planned_leave_6m")
