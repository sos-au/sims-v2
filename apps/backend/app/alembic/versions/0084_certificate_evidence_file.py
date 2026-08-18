"""Certificate evidence as protected File uploads (Plan 09b Package 2).

Revision ID: 0084_certificate_evidence_file
Revises: 0083_document_slots_and_codes
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0084_certificate_evidence_file"
down_revision = "0083_document_slots_and_codes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("sevadar_certificate") as batch_op:
        batch_op.add_column(sa.Column("file_id", sa.String(length=36), nullable=True))
        batch_op.create_index("ix_sevadar_certificate_file_id", ["file_id"])
        batch_op.create_foreign_key(
            "fk_sevadar_certificate_file",
            "file",
            ["file_id"],
            ["id"],
        )
        batch_op.drop_column("document_url")


def downgrade() -> None:
    with op.batch_alter_table("sevadar_certificate") as batch_op:
        batch_op.add_column(sa.Column("document_url", sa.String(length=500), nullable=True))
        batch_op.drop_constraint("fk_sevadar_certificate_file", type_="foreignkey")
        batch_op.drop_index("ix_sevadar_certificate_file_id")
        batch_op.drop_column("file_id")
