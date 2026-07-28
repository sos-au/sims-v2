"""Use username as local login identity.

Revision ID: 0033_username_login_identity
Revises: 0032_local_identity_sessions
Create Date: 2026-07-28
"""

from typing import Any, cast

import sqlalchemy as sa
from alembic import op

revision = "0033_username_login_identity"
down_revision = "0032_local_identity_sessions"
branch_labels = None
depends_on = None


def _set_sqlite_foreign_keys(enabled: bool) -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        bind.exec_driver_sql(f"PRAGMA foreign_keys={'ON' if enabled else 'OFF'}")


def _column(table_name: str, column_name: str) -> dict[str, Any] | None:
    for column in sa.inspect(op.get_bind()).get_columns(table_name):
        if column["name"] == column_name:
            return cast(dict[str, Any], column)
    return None


def upgrade() -> None:
    _set_sqlite_foreign_keys(False)

    if _column("user", "username") is None:
        with op.batch_alter_table("user") as batch_op:
            batch_op.add_column(sa.Column("username", sa.String(length=255), nullable=True))

        op.execute(
            "UPDATE user "
            "SET username = lower(COALESCE(NULLIF(trim(email), ''), id)) "
            "WHERE username IS NULL OR trim(username) = ''"
        )

        with op.batch_alter_table("user") as batch_op:
            batch_op.alter_column(
                "username",
                existing_type=sa.String(length=255),
                nullable=False,
            )
            batch_op.create_unique_constraint("uq_user_username", ["username"])
            batch_op.create_index("ix_user_username", ["username"])

    user_email = _column("user", "email")
    if user_email is not None and not user_email["nullable"]:
        with op.batch_alter_table("user") as batch_op:
            batch_op.alter_column(
                "email",
                existing_type=sa.String(length=255),
                nullable=True,
            )

    identity_email = _column("identity_account", "email")
    if identity_email is not None and not identity_email["nullable"]:
        with op.batch_alter_table("identity_account") as batch_op:
            batch_op.alter_column(
                "email",
                existing_type=sa.String(length=255),
                nullable=True,
            )


def downgrade() -> None:
    # Username now belongs to the initial schema; leave downgrade non-destructive.
    pass
