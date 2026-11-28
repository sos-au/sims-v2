"""Record explicit area-lead reconfirmation without changing EOIs or event seva."""

import sqlalchemy as sa
from alembic import op

revision = "0162_tour_reconfirm"
down_revision = "0161_tour_review_availability"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tour_eoi_allocation", sa.Column("reviewed_tour_available", sa.Boolean(), nullable=True)
    )


def downgrade() -> None:
    table = sa.table("tour_eoi_allocation", sa.column("reviewed_tour_available"))
    if (
        op.get_bind()
        .execute(sa.select(1).where(table.c.reviewed_tour_available.is_not(None)).limit(1))
        .first()
    ):
        raise RuntimeError(
            "Cannot discard tour seva reconfirmations. Restore a pre-upgrade backup."
        )
    op.drop_column("tour_eoi_allocation", "reviewed_tour_available")
