"""Keep each tour placement, but retire the primary/secondary ranking.

The two per-target uniqueness rules still apply. On downgrade we cannot infer
an old label even for a single placement: it might have been secondary. Refuse
to invent ranks, delete plans or rewrite historical audit entries.
"""

import sqlalchemy as sa
from alembic import op

revision = "0153_tour_eoi_unranked"
down_revision = "0152_tour_eoi_applicant_plans"
branch_labels = None
depends_on = None

TABLE = "tour_eoi_allocation"


def _check_sqlite_rebuild() -> None:
    bind = op.get_bind()
    # The stock allocation table has no triggers. Alembic rebuilds this table
    # on SQLite, which would silently drop a locally installed trigger. Its
    # body could use the obsolete column, so do not blindly recreate it either.
    if (
        bind.dialect.name == "sqlite"
        and bind.execute(
            sa.text("SELECT 1 FROM sqlite_master WHERE type='trigger' AND tbl_name=:table LIMIT 1"),
            {"table": TABLE},
        ).first()
    ):
        raise RuntimeError("Review custom tour allocation triggers before migrating this table.")


def upgrade() -> None:
    _check_sqlite_rebuild()
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_constraint("uq_tour_alloc_eoi_kind", type_="unique")
        batch.drop_constraint("uq_tour_alloc_person_kind", type_="unique")
        batch.drop_constraint("ck_tour_alloc_kind", type_="check")
        batch.drop_column("kind")


def downgrade() -> None:
    if op.get_bind().execute(sa.text("SELECT 1 FROM tour_eoi_allocation LIMIT 1")).first():
        raise RuntimeError(
            "Cannot downgrade existing unranked tour placements: the old ranks cannot "
            "be reconstructed reliably. Restore a pre-upgrade backup to retain ranks."
        )
    _check_sqlite_rebuild()
    with op.batch_alter_table(TABLE) as batch:
        batch.add_column(sa.Column("kind", sa.String(10), nullable=False))
        batch.create_check_constraint("ck_tour_alloc_kind", "kind IN ('primary','secondary')")
        batch.create_unique_constraint(
            "uq_tour_alloc_eoi_kind", ["event_id", "submission_id", "kind"]
        )
        batch.create_unique_constraint(
            "uq_tour_alloc_person_kind", ["event_id", "sevadar_id", "kind"]
        )
