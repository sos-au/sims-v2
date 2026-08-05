"""Enforce append-only ``audit_log`` (Plan 10 Package 3).

Revision ID: 0059_audit_append_only
Revises: 0058_audit_history_convergence

Drops ``audit_log`` updated_at rewrite triggers (incompatible with immutability)
and installs BEFORE UPDATE/DELETE abort triggers for SQLite and MySQL.

Runtime DB role GRANT splits are not applied here: Compose ``sims`` remains
schema owner; SQLite has no grant model. Hosted MySQL app-role grants are a
follow-on when the maintenance principal exists.
"""

from __future__ import annotations

from alembic import op
from sqlalchemy import text

from app.services.audit_append_only import (
    UPDATED_AT_TRIGGERS,
    create_append_only_triggers,
    drop_append_only_triggers,
)

revision = "0059_audit_append_only"
down_revision = "0058_audit_history_convergence"
branch_labels = None
depends_on = None


def _quote(identifier: str, dialect: str) -> str:
    if dialect == "mysql":
        return f"`{identifier.replace('`', '``')}`"
    return f'"{identifier.replace(chr(34), chr(34) * 2)}"'


def _drop_updated_at_triggers(bind, dialect: str) -> None:
    for name in UPDATED_AT_TRIGGERS:
        bind.execute(text(f"DROP TRIGGER IF EXISTS {_quote(name, dialect)}"))


def _restore_sqlite_updated_at_triggers(bind) -> None:
    # Mirror revision 0049 strict triggers for audit_log only.
    bind.execute(
        text(
            'CREATE TRIGGER IF NOT EXISTS "trg_audit_log_updated_at_not_null" '
            'BEFORE UPDATE OF "updated_at" ON "audit_log" '
            'FOR EACH ROW WHEN NEW."updated_at" IS NULL BEGIN '
            "SELECT RAISE(ABORT, 'updated_at cannot be NULL'); END"
        )
    )
    bind.execute(
        text(
            'CREATE TRIGGER IF NOT EXISTS "trg_audit_log_updated_at" '
            'AFTER UPDATE ON "audit_log" FOR EACH ROW '
            "WHEN NEW.\"updated_at\" IS NOT STRFTIME('%Y-%m-%d %H:%M:%S', 'now') BEGIN "
            "UPDATE \"audit_log\" SET \"updated_at\" = STRFTIME('%Y-%m-%d %H:%M:%S', 'now') "
            'WHERE "id" = NEW."id"; END'
        )
    )


def _restore_mysql_updated_at_trigger(bind) -> None:
    bind.execute(
        text(
            "CREATE TRIGGER `trg_audit_log_updated_at` "
            "BEFORE UPDATE ON `audit_log` FOR EACH ROW BEGIN "
            "IF NEW.`updated_at` IS NULL THEN "
            "SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'updated_at cannot be NULL'; "
            "END IF; SET NEW.`updated_at` = UTC_TIMESTAMP(); END"
        )
    )


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name
    if dialect not in {"sqlite", "mysql"}:
        raise RuntimeError(f"audit append-only enforcement is not implemented for {dialect}")
    _drop_updated_at_triggers(bind, dialect)
    drop_append_only_triggers(bind)
    create_append_only_triggers(bind)


def downgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name
    if dialect not in {"sqlite", "mysql"}:
        raise RuntimeError(f"audit append-only enforcement is not implemented for {dialect}")
    drop_append_only_triggers(bind)
    _drop_updated_at_triggers(bind, dialect)
    if dialect == "sqlite":
        _restore_sqlite_updated_at_triggers(bind)
    else:
        _restore_mysql_updated_at_trigger(bind)
