"""Add sevadar_document_type + sevadar_document tables.

Revision ID: 0025_sevadar_documents
Revises: 0024_legacy_sevadar_id
Create Date: 2026-07-13
"""

import sqlalchemy as sa
from alembic import op

revision = "0025_sevadar_documents"
down_revision = "0024_legacy_sevadar_id"
branch_labels = None
depends_on = None

CHAR36 = sa.String(36)


def upgrade() -> None:
    op.create_table(
        "sevadar_document_type",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("is_required", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("name", name="uq_sevadar_document_type_name"),
    )

    op.create_table(
        "sevadar_document",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("sevadar_id", CHAR36, sa.ForeignKey("sevadar.id"), nullable=False),
        sa.Column(
            "document_type_id", CHAR36, sa.ForeignKey("sevadar_document_type.id"), nullable=False
        ),
        sa.Column("document_date", sa.Date(), nullable=True),
        sa.Column("file_id", CHAR36, sa.ForeignKey("file.id"), nullable=False),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_sevadar_document_sevadar", "sevadar_document", ["sevadar_id"])
    op.create_index("ix_sevadar_document_type", "sevadar_document", ["document_type_id"])


def downgrade() -> None:
    op.drop_table("sevadar_document")
    op.drop_table("sevadar_document_type")
