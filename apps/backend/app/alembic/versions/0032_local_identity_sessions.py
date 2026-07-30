"""Add local identity and session tables.

Revision ID: 0032_local_identity_sessions
Revises: 0031_dev_fixture_marker
Create Date: 2026-07-28
"""

import uuid
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "0032_local_identity_sessions"
down_revision = "0031_dev_fixture_marker"
branch_labels = None
depends_on = None


def _new_uuid() -> str:
    return str(uuid.uuid7())


def _utc_now_naive() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _set_sqlite_foreign_keys(enabled: bool) -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        bind.exec_driver_sql(f"PRAGMA foreign_keys={'ON' if enabled else 'OFF'}")


def _has_column(table_name: str, column_name: str) -> bool:
    return column_name in {
        column["name"] for column in sa.inspect(op.get_bind()).get_columns(table_name)
    }


def _identity_account_table():
    return sa.table(
        "identity_account",
        sa.column("id", sa.String(length=36)),
        sa.column("created_by", sa.String(length=36)),
        sa.column("created_at", sa.DateTime()),
        sa.column("updated_by", sa.String(length=36)),
        sa.column("updated_at", sa.DateTime()),
        sa.column("user_id", sa.String(length=36)),
        sa.column("provider", sa.String(length=32)),
        sa.column("issuer", sa.String(length=255)),
        sa.column("subject", sa.String(length=255)),
        sa.column("email", sa.String(length=255)),
        sa.column("verified_at", sa.DateTime()),
    )


def _legacy_user_table():
    return sa.table(
        "user",
        sa.column("id", sa.String(length=36)),
        sa.column("email", sa.String(length=255)),
        sa.column("clerk_user_id", sa.String(length=64)),
    )


def _backfill_legacy_identity_accounts() -> None:
    if not _has_column("user", "clerk_user_id"):
        return
    user_table = _legacy_user_table()
    rows = (
        op.get_bind()
        .execute(
            sa.select(user_table.c.id, user_table.c.email, user_table.c.clerk_user_id).where(
                user_table.c.clerk_user_id.is_not(None)
            )
        )
        .mappings()
        .all()
    )
    if not rows:
        return
    now = _utc_now_naive()
    op.bulk_insert(
        _identity_account_table(),
        [
            {
                "id": _new_uuid(),
                "created_by": None,
                "created_at": now,
                "updated_by": None,
                "updated_at": now,
                "user_id": row["id"],
                "provider": "legacy-clerk",
                "issuer": "legacy",
                "subject": row["clerk_user_id"],
                "email": row["email"],
                "verified_at": None,
            }
            for row in rows
        ],
    )


def _restore_legacy_user_subjects() -> None:
    user_table = _legacy_user_table()
    identity_table = _identity_account_table()
    connection = op.get_bind()
    rows = (
        connection.execute(
            sa.select(identity_table.c.user_id, identity_table.c.subject).where(
                identity_table.c.provider == "legacy-clerk"
            )
        )
        .mappings()
        .all()
    )
    for row in rows:
        connection.execute(
            user_table.update()
            .where(user_table.c.id == row["user_id"])
            .values(clerk_user_id=row["subject"])
        )


def upgrade() -> None:
    _set_sqlite_foreign_keys(False)
    if not _has_column("user", "security_version"):
        op.add_column(
            "user",
            sa.Column("security_version", sa.Integer(), server_default="1", nullable=False),
        )

    op.create_table(
        "identity_account",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("issuer", sa.String(length=255), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("verified_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.UniqueConstraint("provider", "issuer", "subject", name="uq_identity_account_subject"),
    )
    op.create_index("ix_identity_account_user_id", "identity_account", ["user_id"])
    op.create_index("ix_identity_account_provider", "identity_account", ["provider"])
    op.create_index("ix_identity_account_email", "identity_account", ["email"])

    op.create_table(
        "local_credential",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("password_hash", sa.String(length=128), nullable=False),
        sa.Column("password_salt", sa.String(length=64), nullable=False),
        sa.Column("iterations", sa.Integer(), nullable=False),
        sa.Column("password_changed_at", sa.DateTime(), nullable=False),
        sa.Column("force_change", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.UniqueConstraint("user_id"),
    )
    op.create_index("ix_local_credential_user_id", "local_credential", ["user_id"])

    op.create_table(
        "auth_session",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("token_digest", sa.String(length=64), nullable=False, unique=True),
        sa.Column("csrf_token", sa.String(length=64), nullable=False),
        sa.Column("assurance_level", sa.String(length=32), nullable=False),
        sa.Column("user_security_version", sa.Integer(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False),
        sa.Column("idle_expires_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
    )
    op.create_index("ix_auth_session_user_id", "auth_session", ["user_id"])
    op.create_index("ix_auth_session_token_digest", "auth_session", ["token_digest"])
    op.create_index("ix_auth_session_idle_expires_at", "auth_session", ["idle_expires_at"])
    op.create_index("ix_auth_session_expires_at", "auth_session", ["expires_at"])
    op.create_index("ix_auth_session_revoked_at", "auth_session", ["revoked_at"])

    _backfill_legacy_identity_accounts()
    if _has_column("user", "clerk_user_id"):
        with op.batch_alter_table("user") as batch_op:
            batch_op.drop_index("ix_user_clerk_user_id")
            batch_op.drop_constraint("uq_user_clerk_user_id", type_="unique")
            batch_op.drop_column("clerk_user_id")


def downgrade() -> None:
    _set_sqlite_foreign_keys(False)
    op.drop_index("ix_auth_session_revoked_at", table_name="auth_session")
    op.drop_index("ix_auth_session_expires_at", table_name="auth_session")
    op.drop_index("ix_auth_session_idle_expires_at", table_name="auth_session")
    op.drop_index("ix_auth_session_token_digest", table_name="auth_session")
    op.drop_index("ix_auth_session_user_id", table_name="auth_session")
    op.drop_table("auth_session")

    op.drop_index("ix_local_credential_user_id", table_name="local_credential")
    op.drop_table("local_credential")

    with op.batch_alter_table("user") as batch_op:
        batch_op.add_column(sa.Column("clerk_user_id", sa.String(length=64), nullable=True))
    _restore_legacy_user_subjects()

    op.drop_index("ix_identity_account_email", table_name="identity_account")
    op.drop_index("ix_identity_account_provider", table_name="identity_account")
    op.drop_index("ix_identity_account_user_id", table_name="identity_account")
    op.drop_table("identity_account")

    op.execute("UPDATE user SET clerk_user_id = id WHERE clerk_user_id IS NULL")
    with op.batch_alter_table("user") as batch_op:
        batch_op.alter_column(
            "clerk_user_id",
            existing_type=sa.String(length=64),
            nullable=False,
        )
        batch_op.create_unique_constraint("uq_user_clerk_user_id", ["clerk_user_id"])
        batch_op.create_index("ix_user_clerk_user_id", ["clerk_user_id"])
        if _has_column("user", "security_version"):
            batch_op.drop_column("security_version")
