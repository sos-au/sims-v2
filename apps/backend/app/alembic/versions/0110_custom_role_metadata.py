"""Add metadata required for safe custom role management."""

from __future__ import annotations

from contextlib import contextmanager

import sqlalchemy as sa
from alembic import op

from app.models.role_enum import ROLE_META, role_id
from app.services.auth import seed_rbac

revision = "0110_custom_role_metadata"
down_revision = "0109_attendance_retention_followup"
branch_labels = None
depends_on = None


@contextmanager
def _sqlite_foreign_keys_disabled(bind):
    if bind.dialect.name != "sqlite":
        yield
        return
    enabled = bool(bind.exec_driver_sql("PRAGMA foreign_keys").scalar())
    if not enabled:
        yield
        return
    with op.get_context().autocommit_block():
        bind.exec_driver_sql("PRAGMA foreign_keys = OFF")
        try:
            yield
        finally:
            bind.exec_driver_sql("PRAGMA foreign_keys = ON")


def upgrade() -> None:
    op.add_column("role", sa.Column("label", sa.String(length=120), nullable=True))
    op.add_column("role", sa.Column("label_key", sa.String(length=120), nullable=True))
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
    op.add_column("role", sa.Column("owner_centre_id", sa.String(length=36), nullable=True))

    bind = op.get_bind()
    seed_rbac(bind)
    for role, metadata in ROLE_META.items():
        bind.execute(
            sa.text(
                "UPDATE role SET label = :label, label_key = :label_key, is_system = 1, "
                "is_active = 1, version = 1 "
                "WHERE id = :id"
            ),
            {
                "id": role_id(role),
                "label": metadata["label"],
                "label_key": metadata["label"].strip().casefold(),
            },
        )

    op.create_index("uq_role_label_key", "role", ["label_key"], unique=True)
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        with _sqlite_foreign_keys_disabled(bind):
            with op.batch_alter_table("role", recreate="always") as batch_op:
                batch_op.alter_column("is_system", server_default=None)
                batch_op.alter_column("is_active", server_default=None)
                batch_op.alter_column("version", server_default=None)
    else:
        for column in ("is_system", "is_active", "version"):
            op.alter_column("role", column, server_default=None)


def downgrade() -> None:
    bind = op.get_bind()
    custom_role_count = bind.execute(
        sa.text("SELECT COUNT(*) FROM role WHERE is_system = 0")
    ).scalar_one()
    if custom_role_count:
        raise RuntimeError("Cannot downgrade while custom roles exist.")
    op.drop_index("uq_role_label_key", table_name="role")
    op.drop_column("role", "owner_centre_id")
    op.drop_column("role", "version")
    op.drop_column("role", "is_active")
    op.drop_column("role", "is_system")
    op.drop_column("role", "label_key")
    op.drop_column("role", "label")
