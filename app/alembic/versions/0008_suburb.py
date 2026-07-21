"""Create the suburb reference table.

Backs the state-scoped suburb dropdown on member forms. Seeded from the legacy
configmgmt_address list via scripts/seed_suburbs.py.

Revision ID: 0008_suburb
Revises: 0007_seed_roles_permissions
Create Date: 2026-06-08
"""

import sqlalchemy as sa
from alembic import op

revision = "0008_suburb"
down_revision = "0007_seed_roles_permissions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "suburb",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column(
            "state",
            sa.Enum("NSW", "VIC", "WA", "SA", "QLD", "ACT", "TAS", "NT", name="australianstate"),
            nullable=False,
        ),
        sa.Column("postcode", sa.String(4), nullable=True),
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("name", "state", name="uq_suburb_name_state"),
    )
    op.create_index("ix_suburb_state", "suburb", ["state"])
    op.create_index("ix_suburb_name", "suburb", ["name"])


def downgrade() -> None:
    op.drop_table("suburb")
