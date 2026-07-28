"""Add dev fixture marker table.

Revision ID: 0031_dev_fixture_marker
Revises: 0030_seva_area_perm
Create Date: 2026-07-28
"""

import sqlalchemy as sa
from alembic import op

revision = "0031_dev_fixture_marker"
down_revision = "0030_seva_area_perm"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dev_fixture_marker",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("marker", sa.String(length=64), nullable=False, unique=True),
        sa.Column("seed_version", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("dev_fixture_marker")
