"""Plan 10 Package 3 — ``audit_log`` append-only database enforcement helpers.

Triggers deny UPDATE/DELETE. INSERT remains open for the canonical writer.
SQLite cannot express GRANT splits; MySQL app-role grants remain a hosted-profile
follow-on (Compose ``sims`` is still schema owner today).
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine
from sqlmodel import Session

APPEND_ONLY_ABORT_MESSAGE = "audit_log is append-only"
APPEND_ONLY_UPDATE_TRIGGER = "trg_audit_log_append_only_update"
APPEND_ONLY_DELETE_TRIGGER = "trg_audit_log_append_only_delete"
APPEND_ONLY_TRIGGERS = (APPEND_ONLY_UPDATE_TRIGGER, APPEND_ONLY_DELETE_TRIGGER)
UPDATED_AT_TRIGGERS = ("trg_audit_log_updated_at", "trg_audit_log_updated_at_not_null")


def _quote(identifier: str, dialect: str) -> str:
    if dialect == "mysql":
        return f"`{identifier.replace('`', '``')}`"
    return f'"{identifier.replace(chr(34), chr(34) * 2)}"'


def _dialect_name(bind: Connection | Engine) -> str:
    return bind.dialect.name


def _resolve_connection(bind: Connection | Engine | Session) -> Connection:
    if isinstance(bind, Connection):
        return bind
    if isinstance(bind, Session):
        return bind.connection()
    if isinstance(bind, Engine):
        # Prefer an explicit Connection; Engine.connect() is only for short probes.
        return bind.connect()
    raise TypeError(f"unsupported bind type: {type(bind)!r}")


def append_only_triggers_installed(bind: Connection | Engine | Session) -> bool:
    """Return True when both append-only triggers are present."""
    connection = _resolve_connection(bind)
    close_after = isinstance(bind, Engine)
    try:
        dialect = _dialect_name(connection)
        if dialect == "sqlite":
            names = {
                r[0]
                for r in connection.execute(
                    text(
                        "SELECT name FROM sqlite_master WHERE type = 'trigger' "
                        "AND (name = :u OR name = :d)"
                    ),
                    {"u": APPEND_ONLY_UPDATE_TRIGGER, "d": APPEND_ONLY_DELETE_TRIGGER},
                ).all()
            }
            return set(APPEND_ONLY_TRIGGERS) <= names
        if dialect == "mysql":
            rows = connection.execute(text("SHOW TRIGGERS")).all()
            # SHOW TRIGGERS columns: Trigger, Event, Table, Statement, Timing, ...
            names = {str(r[0]) for r in rows}
            return set(APPEND_ONLY_TRIGGERS) <= names
        raise RuntimeError(f"audit append-only helpers unsupported for dialect {dialect}")
    finally:
        if close_after:
            connection.close()


def assert_audit_log_mutable(db: Session) -> None:
    """Fail closed when runtime code attempts UPDATE under append-only triggers."""
    if append_only_triggers_installed(db):
        raise RuntimeError(
            "audit_log is append-only; drop maintenance triggers only from Alembic "
            "or an approved maintenance window"
        )


def drop_append_only_triggers(bind: Connection) -> None:
    dialect = _dialect_name(bind)
    if dialect not in {"sqlite", "mysql"}:
        raise RuntimeError(f"audit append-only unsupported for {dialect}")
    for name in APPEND_ONLY_TRIGGERS:
        bind.execute(text(f"DROP TRIGGER IF EXISTS {_quote(name, dialect)}"))


def create_append_only_triggers(bind: Connection) -> None:
    dialect = _dialect_name(bind)
    if dialect == "sqlite":
        bind.execute(
            text(
                f'CREATE TRIGGER IF NOT EXISTS "{APPEND_ONLY_UPDATE_TRIGGER}" '
                'BEFORE UPDATE ON "audit_log" FOR EACH ROW BEGIN '
                f"SELECT RAISE(ABORT, '{APPEND_ONLY_ABORT_MESSAGE}'); END"
            )
        )
        bind.execute(
            text(
                f'CREATE TRIGGER IF NOT EXISTS "{APPEND_ONLY_DELETE_TRIGGER}" '
                'BEFORE DELETE ON "audit_log" FOR EACH ROW BEGIN '
                f"SELECT RAISE(ABORT, '{APPEND_ONLY_ABORT_MESSAGE}'); END"
            )
        )
        return
    if dialect == "mysql":
        # A connection-local flag lets maintenance deletes remain transactional.
        drop_append_only_triggers(bind)
        bind.execute(
            text(
                f"CREATE TRIGGER `{APPEND_ONLY_UPDATE_TRIGGER}` "
                "BEFORE UPDATE ON `audit_log` FOR EACH ROW BEGIN "
                "IF COALESCE(@sims_allow_audit_mutation, 0) = 0 THEN "
                f"SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '{APPEND_ONLY_ABORT_MESSAGE}'; "
                "END IF; END"
            )
        )
        bind.execute(
            text(
                f"CREATE TRIGGER `{APPEND_ONLY_DELETE_TRIGGER}` "
                "BEFORE DELETE ON `audit_log` FOR EACH ROW BEGIN "
                "IF COALESCE(@sims_allow_audit_mutation, 0) = 0 THEN "
                f"SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '{APPEND_ONLY_ABORT_MESSAGE}'; "
                "END IF; END"
            )
        )
        return
    raise RuntimeError(f"audit append-only unsupported for {dialect}")


@contextmanager
def audit_log_mutation_window(bind: Connection) -> Iterator[None]:
    """Allow deletion cleanup without breaking the surrounding transaction."""
    connection = _resolve_connection(bind)
    close_after = isinstance(bind, Engine)
    try:
        dialect = _dialect_name(connection)
        installed = append_only_triggers_installed(connection)
        if dialect == "mysql":
            if not installed:
                raise RuntimeError("audit append-only triggers are unavailable")
            connection.execute(text("SET @sims_allow_audit_mutation = 1"))
            try:
                yield
            finally:
                connection.execute(text("SET @sims_allow_audit_mutation = NULL"))
            return
        if installed:
            drop_append_only_triggers(connection)
        try:
            yield
        finally:
            if installed:
                create_append_only_triggers(connection)
    finally:
        if close_after:
            connection.close()


def run_with_audit_mutation_window(bind: Connection, fn: Callable[[], None]) -> None:
    with audit_log_mutation_window(bind):
        fn()
