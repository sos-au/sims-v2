"""Store the centre that owns this database."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0130_database_centre"
down_revision = "0129_sangat_required_identity_fields"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "database_centre",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("singleton", sa.Integer(), nullable=False),
        sa.Column("centre_id", sa.String(length=36), nullable=False),
        sa.CheckConstraint("singleton = 1", name="ck_database_centre_singleton"),
        sa.ForeignKeyConstraint(["centre_id"], ["centre.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("singleton", name="uq_database_centre_singleton"),
    )
    op.create_index(
        "ix_database_centre_centre_id",
        "database_centre",
        ["centre_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_database_centre_centre_id", table_name="database_centre")
    op.drop_table("database_centre")
