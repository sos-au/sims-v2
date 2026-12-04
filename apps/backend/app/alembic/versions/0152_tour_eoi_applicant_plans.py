"""Anchor each allocation to an EOI; permit drafts without a local SIMS person."""

import sqlalchemy as sa
from alembic import op

from app.core.tour_eoi_identity import identity_digest_v1, verified_reference_v1

revision = "0152_tour_eoi_applicant_plans"
down_revision = "0151_tour_eoi_sources"
branch_labels = None
depends_on = None

TABLE = "tour_eoi_allocation"
FK = "fk_tour_eoi_allocation_sevadar_id"
NAMES = {"fk": "fk_%(table_name)s_%(column_0_name)s"}


def _person_fk() -> str:
    for key in sa.inspect(op.get_bind()).get_foreign_keys(TABLE):
        if key["constrained_columns"] == ["sevadar_id"]:
            return key["name"] or FK
    raise RuntimeError("Tour allocation has no sevadar foreign key.")


def upgrade() -> None:
    with op.batch_alter_table(TABLE, naming_convention=NAMES) as batch:
        batch.drop_constraint(_person_fk(), type_="foreignkey")
        batch.alter_column("sevadar_id", existing_type=sa.String(36), nullable=True)
        batch.create_foreign_key(FK, "sevadar", ["sevadar_id"], ["id"], ondelete="SET NULL")
        batch.add_column(
            sa.Column("person_pinned", sa.Boolean(), nullable=False, server_default=sa.true())
        )
        batch.add_column(sa.Column("identity_hash", sa.String(64), nullable=True))
        batch.add_column(sa.Column("source_location_slug", sa.String(64), nullable=True))
        batch.add_column(sa.Column("verified_reference_hash", sa.String(64), nullable=True))
        batch.add_column(sa.Column("observed_person_hash", sa.String(64), nullable=True))
        batch.create_unique_constraint(
            "uq_tour_alloc_eoi_kind", ["event_id", "submission_id", "kind"]
        )
        batch.create_unique_constraint(
            "uq_tour_alloc_eoi_target", ["event_id", "submission_id", "target_id"]
        )
    bind = op.get_bind()
    # Missing/superseded mirror rows have no source evidence. Leave their digest
    # null: they can be reviewed/removed but cannot silently become eligible.
    rows = bind.execute(
        sa.text(
            "SELECT DISTINCT s.id,s.centre_id,s.location_slug,s.form_id,s.identity_mode,"
            "s.external_reference_id,s.initials,s.guest_name FROM tour_eoi_submission s "
            "JOIN tour_eoi_allocation p ON p.submission_id=s.id"
        )
    ).all()
    if rows:
        bind.execute(
            sa.text(
                "UPDATE tour_eoi_allocation SET identity_hash=:digest, "
                "source_location_slug=:slug, verified_reference_hash=:reference "
                "WHERE submission_id=:id"
            ),
            [
                {
                    "digest": identity_digest_v1(*r[1:]),
                    "id": r[0],
                    "slug": r[2],
                    "reference": verified_reference_v1(r[2], r[4], r[5]),
                }
                for r in rows
            ],
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.execute(
        sa.text("SELECT 1 FROM tour_eoi_allocation WHERE sevadar_id IS NULL LIMIT 1")
    ).first():
        raise RuntimeError("Cannot downgrade while Tour EOI drafts exist without a SIMS person.")
    with op.batch_alter_table(TABLE, naming_convention=NAMES) as batch:
        batch.drop_constraint("uq_tour_alloc_eoi_target", type_="unique")
        batch.drop_constraint("uq_tour_alloc_eoi_kind", type_="unique")
        batch.drop_constraint(_person_fk(), type_="foreignkey")
        batch.drop_column("observed_person_hash")
        batch.drop_column("verified_reference_hash")
        batch.drop_column("source_location_slug")
        batch.drop_column("identity_hash")
        batch.drop_column("person_pinned")
        batch.alter_column("sevadar_id", existing_type=sa.String(36), nullable=False)
        batch.create_foreign_key(FK, "sevadar", ["sevadar_id"], ["id"], ondelete="CASCADE")
