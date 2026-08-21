"""Add metadata required for safe custom role management."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from app.models.role_enum import ROLE_META, role_id
from app.services.auth import seed_rbac

revision = "0110_custom_role_metadata"
down_revision = "0109_attendance_retention_followup"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("role", sa.Column("label", sa.String(length=120), nullable=True))
    op.add_column(
        "role",
        sa.Column("is_system", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column(
        "role",
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column(
        "role",
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
    )

    bind = op.get_bind()
    seed_rbac(bind)
    for role, metadata in ROLE_META.items():
        bind.execute(
            sa.text(
                "UPDATE role SET label = :label, is_system = 1, is_active = 1, version = 1 "
                "WHERE id = :id"
            ),
            {"id": role_id(role), "label": metadata["label"]},
        )


def downgrade() -> None:
    op.drop_column("role", "version")
    op.drop_column("role", "is_active")
    op.drop_column("role", "is_system")
    op.drop_column("role", "label")
