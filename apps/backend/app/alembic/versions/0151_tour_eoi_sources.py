"""Scope mirror IDs to their source and retain evidence for manual guest reviews."""

import sqlalchemy as sa
from alembic import op

revision = "0151_tour_eoi_sources"
down_revision = "0150_tour_eoi_allocations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for kind in ("submission", "question"):
        with op.batch_alter_table(f"tour_eoi_{kind}") as batch:
            batch.add_column(sa.Column("location_slug", sa.String(64), nullable=True))
            batch.drop_constraint(f"uq_tour_eoi_{kind}_remote_id", type_="unique")
            batch.create_unique_constraint(
                f"uq_teoi_{kind}_source_id", ["centre_id", "location_slug", "remote_id"]
            )
            if kind == "submission":
                batch.add_column(
                    sa.Column(
                        "snapshot_present", sa.Boolean(), nullable=False, server_default=sa.true()
                    )
                )
                batch.add_column(
                    sa.Column(
                        "identity_mode", sa.String(8), nullable=False, server_default="verified"
                    )
                )
                batch.add_column(sa.Column("guest_name", sa.String(200), nullable=True))
                batch.add_column(
                    sa.Column(
                        "guest_match_version", sa.Integer(), nullable=False, server_default="0"
                    )
                )


def downgrade() -> None:
    for kind in ("question", "submission"):
        with op.batch_alter_table(f"tour_eoi_{kind}") as batch:
            # Refuse to collapse colliding source IDs: the old unique constraint
            # fails safely instead of choosing one centre's data.
            batch.drop_constraint(f"uq_teoi_{kind}_source_id", type_="unique")
            batch.create_unique_constraint(f"uq_tour_eoi_{kind}_remote_id", ["remote_id"])
            batch.drop_column("location_slug")
            if kind == "submission":
                for name in (
                    "snapshot_present",
                    "guest_name",
                    "identity_mode",
                    "guest_match_version",
                ):
                    batch.drop_column(name)
