"""Add staged permanent person deletion state and remove person soft delete."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0118_person_deletion"
down_revision = "0117_duplicate_review"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "person_deletion_operation",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("status", sa.String(length=40), nullable=False),
        sa.Column("deletion_type", sa.String(length=16), nullable=False),
        sa.Column("centre_id", sa.String(length=36), sa.ForeignKey("centre.id"), nullable=True),
        sa.Column("actor_id", sa.String(length=36), nullable=True),
        sa.Column("reason_code", sa.String(length=64), nullable=True),
        sa.Column("grouped_counts", sa.JSON(), nullable=False),
        sa.Column("staged_keys", sa.JSON(), nullable=False),
        sa.Column("last_error", sa.String(length=500), nullable=True),
        sa.Column("committed_at", sa.DateTime(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_person_deletion_operation_status", "person_deletion_operation", ["status"])
    op.create_index("ix_person_deletion_operation_centre_id", "person_deletion_operation", ["centre_id"])

    bind = op.get_bind()
    from app.services.auth import seed_permissions

    seed_permissions(bind, {"person.delete"})
