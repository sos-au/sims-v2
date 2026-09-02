"""Add deterministic duplicate matching settings and review records."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0117_duplicate_review"
down_revision = "0116_centre_catalogue_scope"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "centre",
        sa.Column("duplicate_match_threshold", sa.Integer(), nullable=True),
    )
    op.create_table(
        "system_setting",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("key", sa.String(length=100), nullable=False),
        sa.Column("value_int", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "value_int >= 0 AND value_int <= 100", name="ck_system_setting_value_int_range"
        ),
        sa.UniqueConstraint("key", name="uq_system_setting_key"),
    )
    op.create_index("ix_system_setting_key", "system_setting", ["key"], unique=False)
    op.create_table(
        "duplicate_review",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("centre_id", sa.String(length=36), sa.ForeignKey("centre.id"), nullable=False),
        sa.Column("candidate_ids", sa.JSON(), nullable=False),
        sa.Column("score", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(length=40), nullable=False),
        sa.Column("field_decisions", sa.JSON(), nullable=False),
        sa.Column("result_sangat_id", sa.String(length=36), nullable=True),
        sa.Column("linked_sangat_id", sa.String(length=36), nullable=True),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_duplicate_review_centre_id", "duplicate_review", ["centre_id"])
    op.add_column(
        "duplicate_review",
        sa.Column("candidate_scores", sa.JSON(), nullable=False, server_default="{}"),
    )
    op.create_index(
        "ix_duplicate_review_result_sangat_id", "duplicate_review", ["result_sangat_id"]
    )
    op.create_index(
        "ix_duplicate_review_linked_sangat_id", "duplicate_review", ["linked_sangat_id"]
    )
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "INSERT INTO system_setting "
            "(id, key, value_int, created_at, updated_at) "
            "VALUES (:id, :key, :value, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        ),
        {
            "id": "00000000-0000-7000-8000-000000000117",
            "key": "duplicate_match_threshold",
            "value": 80,
        },
    )


def downgrade() -> None:
    op.drop_index("ix_duplicate_review_linked_sangat_id", table_name="duplicate_review")
    op.drop_index("ix_duplicate_review_result_sangat_id", table_name="duplicate_review")
    op.drop_index("ix_duplicate_review_centre_id", table_name="duplicate_review")
    op.drop_table("duplicate_review")
    op.drop_index("ix_system_setting_key", table_name="system_setting")
    op.drop_table("system_setting")
    op.drop_column("centre", "duplicate_match_threshold")
