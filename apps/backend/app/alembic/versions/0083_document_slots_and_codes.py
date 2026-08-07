"""Plan 200 Package 1: document type codes, slot supersession, ingest fields.

Revision ID: 0083_document_slots_and_codes
Revises: 0082_event_permissions
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0083_document_slots_and_codes"
down_revision = "0082_event_permissions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("sevadar_document_type") as batch_op:
        batch_op.add_column(sa.Column("code", sa.String(length=32), nullable=True))
        batch_op.add_column(
            sa.Column("allows_multiple", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch_op.add_column(
            sa.Column("requires_expiry", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch_op.create_index("ix_sevadar_document_type_code", ["code"])
        batch_op.create_unique_constraint(
            "uq_sevadar_document_type_centre_code",
            ["centre_id", "code"],
        )

    with op.batch_alter_table("sevadar_document") as batch_op:
        batch_op.add_column(sa.Column("expiry_date", sa.Date(), nullable=True))
        batch_op.add_column(sa.Column("waived_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("waiver_note", sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column("superseded_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("superseded_by_id", sa.String(length=36), nullable=True))
        batch_op.alter_column(
            "file_id",
            existing_type=sa.String(length=36),
            nullable=True,
        )
        batch_op.create_index("ix_sevadar_document_superseded_by", ["superseded_by_id"])
        batch_op.create_foreign_key(
            "fk_sevadar_document_superseded_by",
            "sevadar_document",
            ["superseded_by_id"],
            ["id"],
        )


def downgrade() -> None:
    with op.batch_alter_table("sevadar_document") as batch_op:
        batch_op.drop_constraint("fk_sevadar_document_superseded_by", type_="foreignkey")
        batch_op.drop_index("ix_sevadar_document_superseded_by")
        batch_op.drop_column("superseded_by_id")
        batch_op.drop_column("superseded_at")
        batch_op.drop_column("waiver_note")
        batch_op.drop_column("waived_at")
        batch_op.drop_column("expiry_date")
        batch_op.alter_column(
            "file_id",
            existing_type=sa.String(length=36),
            nullable=False,
        )

    with op.batch_alter_table("sevadar_document_type") as batch_op:
        batch_op.drop_constraint("uq_sevadar_document_type_centre_code", type_="unique")
        batch_op.drop_index("ix_sevadar_document_type_code")
        batch_op.drop_column("requires_expiry")
        batch_op.drop_column("allows_multiple")
        batch_op.drop_column("code")
