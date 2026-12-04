"""Source-scoped contact overlays for submitted tour EOIs; no changes to SIMS profiles."""

import sqlalchemy as sa
from alembic import op

revision = "0154_tour_allocation_contacts"
down_revision = "0153_tour_eoi_unranked"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tour_allocation_contact",
        sa.Column("id", sa.String(36), nullable=False, primary_key=True),
        sa.Column("created_by", sa.String(36)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(36)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "submission_id",
            sa.String(36),
            sa.ForeignKey("tour_eoi_submission.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("identity_hash", sa.String(64), nullable=False),
        sa.Column("first_name", sa.String(150)),
        sa.Column("last_name", sa.String(150)),
        sa.Column("phone_number", sa.String(48)),
        sa.UniqueConstraint("submission_id", name="uq_tour_contact_submission"),
    )
    op.create_index(
        "ix_tour_allocation_contact_created_by", "tour_allocation_contact", ["created_by"]
    )


def downgrade() -> None:
    op.drop_table("tour_allocation_contact")
