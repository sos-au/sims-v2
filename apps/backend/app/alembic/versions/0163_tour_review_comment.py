"""Store area-lead workbook comments separately from internal allocation notes."""

import sqlalchemy as sa
from alembic import op

revision = "0163_tour_review_comment"
down_revision = "0162_tour_reconfirm"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tour_eoi_allocation", sa.Column("reviewed_comment", sa.String(500), nullable=True)
    )


def downgrade() -> None:
    table = sa.table("tour_eoi_allocation", sa.column("reviewed_comment"))
    if (
        op.get_bind()
        .execute(sa.select(1).where(table.c.reviewed_comment.is_not(None)).limit(1))
        .first()
    ):
        raise RuntimeError("Cannot discard area-lead comments. Restore a pre-upgrade backup.")
    op.drop_column("tour_eoi_allocation", "reviewed_comment")
