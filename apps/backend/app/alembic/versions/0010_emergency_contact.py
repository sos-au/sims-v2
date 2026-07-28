"""Add emergency_contact table (unified parent + emergency contacts).

Replaces the legacy flat parent_1_*/parent_2_*/emergency_contact_* fields with a
proper table supporting any number of contacts; parents are contacts with
relationship=PARENT. Seeded/migrated by scripts/migrate_emergency_contacts.py.

Revision ID: 0010_emergency_contact
Revises: 0009_languages
Create Date: 2026-06-08
"""

import sqlalchemy as sa
from alembic import op

revision = "0010_emergency_contact"
down_revision = "0009_languages"
branch_labels = None
depends_on = None

CHAR36 = sa.String(36)


def upgrade() -> None:
    op.create_table(
        "emergency_contact",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("sevadar_id", CHAR36, sa.ForeignKey("sevadar.id"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("phone", sa.String(20), nullable=True),
        sa.Column(
            "relationship",
            sa.Enum(
                "PARENT",
                "SPOUSE",
                "SIBLING",
                "CHILD",
                "FAMILY",
                "FRIEND",
                "OTHER",
                name="emergencycontactrelationship",
            ),
            nullable=True,
        ),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("notes", sa.String(255), nullable=True),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_emergency_contact_sevadar", "emergency_contact", ["sevadar_id"])


def downgrade() -> None:
    op.drop_table("emergency_contact")
