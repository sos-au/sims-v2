"""Keep explicitly published tour event days separate from mutable draft allocations."""

import sqlalchemy as sa
from alembic import op

revision = "0158_tour_event_seva_days"
down_revision = "0157_tour_coordinator"
branch_labels = None
depends_on = None

TABLE = "tour_event_seva_day"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.String(36), nullable=False, primary_key=True),
        sa.Column("created_by", sa.String(36)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(36)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("allocation_id", sa.String(36), nullable=False),
        sa.Column("submission_id", sa.String(36), nullable=False),
        sa.Column("source_location_slug", sa.String(64), nullable=False),
        sa.Column("identity_hash", sa.String(64)),
        sa.Column("verified_reference_hash", sa.String(64)),
        sa.Column("display_name", sa.String(300), nullable=False),
        sa.Column("area_label", sa.String(1024), nullable=False),
        sa.Column("event_id", sa.String(36), sa.ForeignKey("event.id"), nullable=False),
        sa.Column("seva_area_id", sa.String(36), sa.ForeignKey("seva_area.id"), nullable=False),
        sa.Column("service_date", sa.Date(), nullable=False),
        sa.Column("sevadar_id", sa.String(36), sa.ForeignKey("sevadar.id")),
        sa.Column("seva_id", sa.String(36), sa.ForeignKey("seva.id")),
        sa.UniqueConstraint(
            "event_id",
            "seva_area_id",
            "submission_id",
            "service_date",
            name="uq_tour_day_submission",
        ),
        sa.UniqueConstraint(
            "event_id", "seva_area_id", "sevadar_id", "service_date", name="uq_tour_day_person"
        ),
        sa.UniqueConstraint(
            "event_id",
            "seva_area_id",
            "verified_reference_hash",
            "service_date",
            name="uq_tour_day_reference",
        ),
        sa.CheckConstraint(
            "seva_id IS NULL OR sevadar_id IS NOT NULL", name="ck_tour_day_seva_person"
        ),
    )
    op.create_index("ix_tour_event_seva_day_created_by", TABLE, ["created_by"])
    op.create_index("ix_tour_event_seva_day_seva_id", TABLE, ["seva_id"])
    op.create_index("ix_tour_day_event_date", TABLE, ["event_id", "service_date"])


def downgrade() -> None:
    if op.get_bind().execute(sa.text("SELECT 1 FROM tour_event_seva_day LIMIT 1")).first():
        raise RuntimeError("Cannot discard published tour seva. Restore a pre-upgrade backup.")
    op.drop_table(TABLE)
