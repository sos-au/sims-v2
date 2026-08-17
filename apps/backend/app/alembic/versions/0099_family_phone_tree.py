"""Attach current phone-tree document to each family household."""

from __future__ import annotations

from importlib import import_module

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "0099_family_phone_tree"
down_revision = "0098_retire_skills"
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()
    has_column = any(
        column["name"] == "phone_tree_file_id"
        for column in inspect(connection).get_columns("family")
    )
    if connection.dialect.name == "sqlite":
        with op.get_context().autocommit_block():
            connection.exec_driver_sql("PRAGMA foreign_keys = OFF")
            with op.batch_alter_table("family", recreate="always") as batch_op:
                if not has_column:
                    batch_op.add_column(
                        sa.Column("phone_tree_file_id", sa.String(length=36), nullable=True)
                    )
                batch_op.create_index("ix_family_phone_tree_file_id", ["phone_tree_file_id"])
                batch_op.create_foreign_key(
                    "fk_family_phone_tree_file",
                    "file",
                    ["phone_tree_file_id"],
                    ["id"],
                )
            connection.exec_driver_sql("PRAGMA foreign_keys = ON")
            updated_at = import_module("app.alembic.versions.0049_updated_at_authority")
            op.execute(updated_at._sqlite_null_trigger("family"))
            op.execute(updated_at._sqlite_trigger("family", strict=True))
        return
    with op.batch_alter_table("family") as batch_op:
        if not has_column:
            batch_op.add_column(
                sa.Column("phone_tree_file_id", sa.String(length=36), nullable=True)
            )
        batch_op.create_index("ix_family_phone_tree_file_id", ["phone_tree_file_id"])
        batch_op.create_foreign_key(
            "fk_family_phone_tree_file",
            "file",
            ["phone_tree_file_id"],
            ["id"],
        )


def downgrade() -> None:
    connection = op.get_bind()
    connection.execute(
        sa.text(
            "UPDATE file SET deleted_at = CURRENT_TIMESTAMP "
            "WHERE entity_type = 'family' AND document_type = 'phone_tree' "
            "AND deleted_at IS NULL "
            "AND id IN (SELECT phone_tree_file_id FROM family "
            "WHERE phone_tree_file_id IS NOT NULL)"
        )
    )
    if connection.dialect.name == "sqlite":
        with op.get_context().autocommit_block():
            connection.exec_driver_sql("PRAGMA foreign_keys = OFF")
            with op.batch_alter_table("family", recreate="always") as batch_op:
                batch_op.drop_constraint("fk_family_phone_tree_file", type_="foreignkey")
                batch_op.drop_index("ix_family_phone_tree_file_id")
                batch_op.drop_column("phone_tree_file_id")
            connection.exec_driver_sql("PRAGMA foreign_keys = ON")
            updated_at = import_module("app.alembic.versions.0049_updated_at_authority")
            op.execute(updated_at._sqlite_null_trigger("family"))
            op.execute(updated_at._sqlite_trigger("family", strict=True))
        return
    with op.batch_alter_table("family") as batch_op:
        batch_op.drop_constraint("fk_family_phone_tree_file", type_="foreignkey")
        batch_op.drop_index("ix_family_phone_tree_file_id")
        batch_op.drop_column("phone_tree_file_id")
