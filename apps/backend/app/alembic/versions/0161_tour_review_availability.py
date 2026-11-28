"""Separate reviewed availability from EOIs and event-day seva."""

import sqlalchemy as sa
from alembic import op

revision = "0161_tour_review_availability"
down_revision = "0160_open_session_index_live_rows"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tour_eoi_allocation", sa.Column("reviewed_availability", sa.JSON(), nullable=True)
    )


def downgrade() -> None:
    table = sa.table("tour_eoi_allocation", sa.column("reviewed_availability"))
    if (
        op.get_bind()
        .execute(sa.select(1).where(table.c.reviewed_availability.is_not(None)).limit(1))
        .first()
    ):
        raise RuntimeError("Cannot discard reviewed availability. Restore a pre-upgrade backup.")
    op.drop_column("tour_eoi_allocation", "reviewed_availability")
