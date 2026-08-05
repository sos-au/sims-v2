"""ID-card batch tables for Paper Print (PDF) — Plan 08 Package 2b-paper.

Revision ID: 0070_id_card_paper_print
Revises: 0069_audit_history_batch_followup
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0070_id_card_paper_print"
down_revision = "0069_audit_history_batch_followup"
branch_labels = None
depends_on = None

C36 = sa.String(36)


def upgrade() -> None:
    op.create_table(
        "id_card_batch",
        sa.Column("id", C36, primary_key=True),
        sa.Column("centre_id", C36, sa.ForeignKey("centre.id"), nullable=False),
        sa.Column("batch_number", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("output_format", sa.String(32), nullable=False),
        sa.Column("item_count", sa.Integer(), nullable=False),
        sa.Column("warning_count", sa.Integer(), nullable=False),
        sa.Column("output_checksum", sa.String(64), nullable=True),
        sa.Column("selection_snapshot_hash", sa.String(64), nullable=True),
        sa.Column("created_by", C36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", C36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
    )
    op.create_index("ix_id_card_batch_centre_id", "id_card_batch", ["centre_id"])
    op.create_index("ix_id_card_batch_batch_number", "id_card_batch", ["batch_number"])
    op.create_index("ix_id_card_batch_status", "id_card_batch", ["status"])
    op.create_index("ix_id_card_batch_output_format", "id_card_batch", ["output_format"])

    op.create_table(
        "id_card_batch_item",
        sa.Column("id", C36, primary_key=True),
        sa.Column("batch_id", C36, sa.ForeignKey("id_card_batch.id"), nullable=False),
        sa.Column("card_id", C36, sa.ForeignKey("id_card.id"), nullable=False),
        sa.Column("sevadar_id", C36, sa.ForeignKey("sevadar.id"), nullable=False),
        sa.Column("print_order", sa.Integer(), nullable=False),
        sa.Column("validation_state", sa.String(32), nullable=False),
        sa.Column("exclusion_reason", sa.String(255), nullable=True),
        sa.Column("created_by", C36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", C36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("batch_id", "card_id", name="uq_id_card_batch_item_card"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
    )
    op.create_index("ix_id_card_batch_item_batch_id", "id_card_batch_item", ["batch_id"])
    op.create_index("ix_id_card_batch_item_card_id", "id_card_batch_item", ["card_id"])
    op.create_index("ix_id_card_batch_item_sevadar_id", "id_card_batch_item", ["sevadar_id"])


def downgrade() -> None:
    op.drop_table("id_card_batch_item")
    op.drop_table("id_card_batch")
