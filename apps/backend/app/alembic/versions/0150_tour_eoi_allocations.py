"""Persist SIMS-owned tour allocation drafts separately from refreshed EOI rows."""

import sqlalchemy as sa
from alembic import op

revision = "0150_tour_eoi_allocations"
down_revision = "0149_attendance_import_fixes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tour_eoi_allocation",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_by", sa.String(36)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(36)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_id", sa.String(36), sa.ForeignKey("event.id"), nullable=False),
        sa.Column("target_id", sa.String(36), sa.ForeignKey("seva_demand.id"), nullable=False),
        sa.Column(
            "sevadar_id",
            sa.String(36),
            sa.ForeignKey("sevadar.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source_centre_id", sa.String(36), sa.ForeignKey("centre.id"), nullable=False),
        sa.Column("submission_id", sa.String(36), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("notes", sa.String(500), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.UniqueConstraint("event_id", "sevadar_id", "kind", name="uq_tour_alloc_person_kind"),
        sa.UniqueConstraint(
            "event_id", "sevadar_id", "target_id", name="uq_tour_alloc_person_target"
        ),
        sa.CheckConstraint("kind IN ('primary','secondary')", name="ck_tour_alloc_kind"),
        sa.CheckConstraint("version > 0", name="ck_tour_alloc_version"),
    )
    for field in ("created_by", "target_id"):
        op.create_index(f"ix_tour_eoi_allocation_{field}", "tour_eoi_allocation", [field])


def downgrade() -> None:
    op.drop_table("tour_eoi_allocation")
