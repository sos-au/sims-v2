"""Add language + sevadar_language tables (clean multi-select for sevadar languages).

Replaces the legacy ENG/HIN/PUN checkboxes plus the messy ``other_languages``
free-text with a single clean catalog. Seeded + migrated by
scripts/migrate_languages.py.

Revision ID: 0009_languages
Revises: 0008_suburb
Create Date: 2026-06-08
"""

import sqlalchemy as sa
from alembic import op

revision = "0009_languages"
down_revision = "0008_suburb"
branch_labels = None
depends_on = None

CHAR36 = sa.String(36)


def upgrade() -> None:
    op.create_table(
        "language",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("code", sa.String(20), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("code", name="uq_language_code"),
    )
    op.create_index("ix_language_code", "language", ["code"])

    op.create_table(
        "sevadar_language",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("sevadar_id", CHAR36, sa.ForeignKey("sevadar.id"), nullable=False),
        sa.Column("language_id", CHAR36, sa.ForeignKey("language.id"), nullable=False),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("sevadar_id", "language_id", name="uq_sevadar_language"),
    )
    op.create_index("ix_sevadar_language_sevadar", "sevadar_language", ["sevadar_id"])


def downgrade() -> None:
    op.drop_table("sevadar_language")
    op.drop_table("language")
