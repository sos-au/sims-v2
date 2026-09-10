"""Add migration completion provenance."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0126_migration_provenance"
down_revision = "0125_drop_sevadar_year_initiated"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "migration_provenance",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("source_identity_digest", sa.String(length=64), nullable=False),
        sa.Column("source_schema_digest", sa.String(length=64), nullable=False),
        sa.Column("source_media_digest", sa.String(length=64), nullable=False),
        sa.Column("mapping_version", sa.String(length=32), nullable=False),
        sa.Column("application_revision", sa.String(length=128), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reconciliation_digest", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_id", name="uq_migration_provenance_run_id"),
    )
    op.create_index(
        "ix_migration_provenance_run_id", "migration_provenance", ["run_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_migration_provenance_run_id", table_name="migration_provenance")
    op.drop_table("migration_provenance")
