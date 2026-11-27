"""The first admin save supersedes deployment defaults; upgrade creates no row."""

import sqlalchemy as sa
from alembic import op

revision = "0156_tour_feed_settings"
down_revision = "0155_tour_contact_links"
branch_labels = None
depends_on = None

TABLE = "tour_eoi_feed_settings"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("api_url", sa.String(512), nullable=False),
        sa.Column("encrypted_key", sa.String(512)),
        sa.Column("location_centres", sa.Text(), nullable=False),
        sa.Column("legacy_location", sa.String(64), nullable=False),
        sa.Column("legacy_centre_code", sa.String(10), nullable=False),
        sa.Column("scope_legacy", sa.Boolean(), nullable=False),
        sa.Column("include_guests", sa.Boolean(), nullable=False),
        sa.Column("sync_enabled", sa.Boolean(), nullable=False),
        sa.Column("interval_minutes", sa.Integer(), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_tour_eoi_feed_singleton"),
    )


def downgrade() -> None:
    if op.get_bind().execute(sa.text("SELECT 1 FROM tour_eoi_feed_settings LIMIT 1")).first():
        raise RuntimeError("Restore a pre-upgrade backup to retain saved Tour EOI settings.")
    op.drop_table(TABLE)
