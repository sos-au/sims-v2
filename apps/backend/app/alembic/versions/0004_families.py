"""Add family and family_member tables.

Revision ID: 0004_families
Revises: 0003_skills_certs
Create Date: 2026-06-05
"""

import sqlalchemy as sa
from alembic import op

revision = "0004_families"
down_revision = "0003_skills_certs"
branch_labels = None
depends_on = None

CHAR36 = sa.String(36)

# MySQL ENUM for AustralianState
_AU_STATES = ("NSW", "VIC", "WA", "SA", "QLD", "ACT", "TAS", "NT")


def upgrade() -> None:
    # family
    op.create_table(
        "family",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column(
            "centre_id",
            CHAR36,
            sa.ForeignKey("centre.id"),
            nullable=True,
        ),
        sa.Column("suburb", sa.String(100), nullable=True),
        sa.Column("state", sa.Enum(*_AU_STATES, name="australianstate"), nullable=True),
        sa.Column("postcode", sa.String(4), nullable=True),
        sa.Column("comments", sa.Text(), nullable=True),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_family_centre_id", "family", ["centre_id"])

    # family_member
    op.create_table(
        "family_member",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column(
            "family_id",
            CHAR36,
            sa.ForeignKey("family.id"),
            nullable=False,
        ),
        sa.Column(
            "member_id",
            CHAR36,
            sa.ForeignKey("member.id"),
            nullable=False,
        ),
        sa.Column("relationship", sa.String(30), nullable=True),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("member_id", name="uq_family_member_member"),
    )
    op.create_index("ix_family_member_family_id", "family_member", ["family_id"])
    op.create_index("ix_family_member_member_id", "family_member", ["member_id"])


def downgrade() -> None:
    # Drop children first
    op.drop_index("ix_family_member_member_id", table_name="family_member")
    op.drop_index("ix_family_member_family_id", table_name="family_member")
    op.drop_table("family_member")

    op.drop_index("ix_family_centre_id", table_name="family")
    op.drop_table("family")
