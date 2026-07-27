"""add removed_at to waitlist_entry

Revision ID: 0016_waitlist_removed_at
Revises: 0015_waitlist_planned_leave
"""

import sqlalchemy as sa
from alembic import op

revision = "0016_waitlist_removed_at"
down_revision = "0015_waitlist_planned_leave"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "waitlist_entry",
        sa.Column("removed_at", sa.DateTime(), nullable=True),
    )
    # Backfill: existing REMOVED entries get a removal stamp so they read sensibly.
    # We don't know the true removal time, so fall back to the last-updated time.
    op.execute(
        "UPDATE waitlist_entry SET removed_at = COALESCE(updated_at, created_at) "
        "WHERE status = 'REMOVED' AND removed_at IS NULL"
    )


def downgrade() -> None:
    op.drop_column("waitlist_entry", "removed_at")
