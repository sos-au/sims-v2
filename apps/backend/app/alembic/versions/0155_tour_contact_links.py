"""Persist planner-confirmed profile links without changing EOIs, profiles or placements."""

import sqlalchemy as sa
from alembic import op

revision = "0155_tour_contact_links"
down_revision = "0154_tour_allocation_contacts"
branch_labels = None
depends_on = None

TABLE = "tour_allocation_contact"


def upgrade() -> None:
    with op.batch_alter_table(TABLE) as batch:
        batch.add_column(sa.Column("confirmed_host", sa.String(16)))
        batch.add_column(sa.Column("confirmed_sevadar_id", sa.String(36)))
        batch.add_column(sa.Column("last_confirmed_person_hash", sa.String(64)))
        batch.add_column(sa.Column("last_confirmed_at", sa.DateTime(timezone=True)))
        batch.create_foreign_key(
            "fk_tour_contact_confirmed_person",
            "sevadar",
            ["confirmed_sevadar_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_unique_constraint(
            "uq_tour_contact_host_person", ["confirmed_host", "confirmed_sevadar_id"]
        )


def downgrade() -> None:
    if (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT 1 FROM tour_allocation_contact "
                "WHERE last_confirmed_person_hash IS NOT NULL LIMIT 1"
            )
        )
        .first()
    ):
        raise RuntimeError("Restore a pre-upgrade backup to retain tour profile confirmations.")
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_constraint("uq_tour_contact_host_person", type_="unique")
        batch.drop_constraint("fk_tour_contact_confirmed_person", type_="foreignkey")
        batch.drop_column("last_confirmed_person_hash")
        batch.drop_column("last_confirmed_at")
        batch.drop_column("confirmed_sevadar_id")
        batch.drop_column("confirmed_host")
