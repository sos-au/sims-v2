"""Import v1 Django admin change history as v2 activity log rows, one for one."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator, Mapping
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlmodel import Session, SQLModel

from app.core.time import as_utc
from app.legacy_migration.context import MigrationContext
from app.legacy_migration.ledger import LedgerEntry
from app.legacy_migration.mappings import MappingBundle, MappingError
from app.legacy_migration.types import (
    Disposition,
    MigrationIssue,
    RunStatus,
    SourceRef,
    StageResult,
)
from app.models.audit_log import AuditLog

_TABLE = "django_admin_log"
_STAGE = "admin_log"
_ISSUE_KIND = "ADMIN_LOG_MAPPING_INVALID"
_ACTIONS = {1: "v1.addition", 2: "v1.change", 3: "v1.deletion"}
_MAX_SOURCE_ROWS = 500_000
_MAX_CONTENT_TYPES = 10_000
_MAX_TARGET_IDS = 1_000_000
_DIGITS = re.compile(r"[0-9]+")
# audit_log column sizes. A longer v1 value is quarantined, never cut.
_LIMITS = {"entity_type": 40, "entity_id": 36, "action": 40, "correlation_id": 64, "reason": 500}

# Python type of a v1 primary key, as SQLite gives it to the stage that made the v2 row.
_KeyType = type[int] | type[str] | None


class _RowError(ValueError):
    """A v1 admin log row cannot be imported without changing a v1 value."""


def _rows(source: sqlite3.Connection, *, batch_size: int) -> Iterator[sqlite3.Row]:
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    cursor = source.execute(f'SELECT * FROM "{_TABLE}" ORDER BY "id" ASC')
    count = 0
    while batch := cursor.fetchmany(batch_size):
        for row in batch:
            count += 1
            if count > _MAX_SOURCE_ROWS:
                raise MappingError(f"source scan exceeds {_MAX_SOURCE_ROWS} rows: {_TABLE}")
            yield row


def _content_types(source: sqlite3.Connection) -> dict[int, tuple[str, str]]:
    rows = source.execute(
        'SELECT "id", "app_label", "model" FROM "django_content_type" ORDER BY "id" LIMIT ?',
        (_MAX_CONTENT_TYPES + 1,),
    ).fetchall()
    if len(rows) > _MAX_CONTENT_TYPES:
        raise MappingError(f"source has more than {_MAX_CONTENT_TYPES} content types")
    return {row[0]: (str(row[1]), str(row[2])) for row in rows}


def _key_type(source: sqlite3.Connection, table: str, column: str) -> _KeyType:
    """Follow SQLite type affinity: integer keys come back as int, text keys as str."""
    for row in source.execute(f'PRAGMA table_info("{table}")'):
        if row[1] != column:
            continue
        declared = str(row[2]).upper()
        if "INT" in declared:
            return int
        if any(marker in declared for marker in ("CHAR", "CLOB", "TEXT")):
            return str
        return None
    return None


def _target_ids(session: Session, table_name: str) -> frozenset[str]:
    table = SQLModel.metadata.tables.get(table_name)
    if table is None:
        raise MappingError(f"unknown target table: {table_name}")
    if "id" not in table.c:
        return frozenset()
    statement = sa.select(table.c.id).limit(_MAX_TARGET_IDS + 1)
    values = session.connection().execute(statement).scalars().all()
    if len(values) > _MAX_TARGET_IDS:
        raise MappingError(f"target table {table_name} has more than {_MAX_TARGET_IDS} rows")
    return frozenset(str(value) for value in values)


class _Entities:
    """Find the v2 record a v1 content type and object ID name, if that record exists."""

    def __init__(
        self, context: MigrationContext, source: sqlite3.Connection, bundle: MappingBundle
    ) -> None:
        self._context = context
        self._source = source
        self._bundle = bundle
        self._content_types = _content_types(source)
        self._key_types: dict[str, _KeyType] = {}
        # Entity stages are complete when this stage runs, so one load per table is current.
        self._existing_ids: dict[str, frozenset[str]] = {}

    def resolve(self, content_type_id: Any, object_id: Any) -> tuple[str, str]:
        if content_type_id is None:
            raise _RowError("v1 content_type_id is empty")
        content_type = self._content_types.get(content_type_id)
        if content_type is None:
            raise _RowError(f"v1 content type {content_type_id!r} is not in django_content_type")
        if not isinstance(object_id, str):
            raise _RowError("v1 object_id is empty or not text")
        app_label, model = content_type
        v1_table = f"{app_label}_{model}"
        mapping = self._bundle.tables.get(v1_table)
        if mapping is None or mapping.target_table is None or mapping.primary_key is None:
            return f"{app_label}.{model}", object_id
        candidate = self._candidate(v1_table, mapping.primary_key, object_id)
        if candidate is None or candidate not in self._existing(mapping.target_table):
            return f"{app_label}.{model}", object_id
        return mapping.target_table, candidate

    def _candidate(self, v1_table: str, primary_key: str, object_id: str) -> str | None:
        if v1_table not in self._key_types:
            self._key_types[v1_table] = _key_type(self._source, v1_table, primary_key)
        key_type = self._key_types[v1_table]
        if key_type is str:
            return str(self._context.target_id(v1_table, object_id))
        if key_type is int and _DIGITS.fullmatch(object_id):
            return str(self._context.target_id(v1_table, int(object_id)))
        return None

    def _existing(self, table_name: str) -> frozenset[str]:
        if table_name not in self._existing_ids:
            self._existing_ids[table_name] = _target_ids(self._context.target_session, table_name)
        return self._existing_ids[table_name]


def _utc_instant(value: Any) -> datetime:
    """v1 runs Django with USE_TZ = True, so a naive action_time is UTC."""
    if isinstance(value, datetime):
        return as_utc(value)
    if not isinstance(value, str) or not value.strip():
        raise _RowError("v1 action_time is empty")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as error:
        raise _RowError("v1 action_time is not a date and time") from error
    return as_utc(parsed)


def _text(values: Mapping[str, Any], column: str) -> str:
    value = values[column]
    if not isinstance(value, str):
        raise _RowError(f"v1 {column} is not text")
    return value


def _audit_row(
    context: MigrationContext, entities: _Entities, values: Mapping[str, Any]
) -> AuditLog:
    flag = values["action_flag"]
    action = _ACTIONS.get(flag) if isinstance(flag, int) else None
    if action is None:
        raise _RowError(f"v1 action_flag {flag!r} is not 1, 2 or 3")
    user_id = values["user_id"]
    if not isinstance(user_id, int) or isinstance(user_id, bool):
        raise _RowError("v1 user_id is not an integer")
    entity_type, entity_id = entities.resolve(values["content_type_id"], values["object_id"])
    fields = {
        "entity_type": entity_type,
        "entity_id": entity_id,
        "action": action,
        "correlation_id": f"legacy-admin-log:{values['id']}",
        "reason": _text(values, "object_repr"),
    }
    for column, limit in _LIMITS.items():
        if len(fields[column]) > limit:
            raise _RowError(f"{column} needs {len(fields[column])} characters; it holds {limit}")
    when = _utc_instant(values["action_time"])
    actor = str(context.target_id("configmgmt_sotsuser", user_id))
    return AuditLog(
        id=str(context.target_id(_TABLE, values["id"])),
        created_by=actor,
        created_at=when,
        updated_by=actor,
        updated_at=when,
        event_class="SYSTEM_IMPORT",
        source="MIGRATION",
        new_value=_text(values, "change_message"),
        **fields,
    )


def _record(
    context: MigrationContext,
    source_ref: SourceRef,
    disposition: Disposition,
    *,
    target: str | None = None,
    reason: str = "",
) -> None:
    if context.ledger is not None:
        context.ledger.add_entry(
            LedgerEntry(source_ref, disposition, target_ref=target, reason=reason)
        )


def _quarantine(context: MigrationContext, source_ref: SourceRef, summary: str) -> str:
    issue = MigrationIssue(_ISSUE_KIND, source_ref, summary)
    context.add_issue(issue)
    _record(context, source_ref, Disposition.QUARANTINED, reason=summary)
    return issue.issue_id


def migrate_admin_log(
    context: MigrationContext,
    source: sqlite3.Connection,
    *,
    batch_size: int = 256,
) -> StageResult:
    """Import every v1 admin log row as one audit_log row, after all entity stages."""
    session: Session = context.target_session
    issue_ids: list[str] = []
    imported: list[tuple[SourceRef, str]] = []
    try:
        entities = _Entities(context, source, context.mapping_bundle or MappingBundle.load())
        with session.begin():
            for row in _rows(source, batch_size=batch_size):
                values = dict(row)
                source_ref = SourceRef.from_row(_TABLE, values["id"], values)
                try:
                    audit = _audit_row(context, entities, values)
                except _RowError as error:
                    issue_ids.append(_quarantine(context, source_ref, str(error)))
                    continue
                session.add(audit)
                imported.append((source_ref, audit.id))
                if len(imported) % batch_size == 0:
                    session.flush()
            session.flush()
            for source_ref, target_id in imported:
                _record(context, source_ref, Disposition.MIGRATE, target=target_id)
        status = RunStatus.BLOCKED if issue_ids else RunStatus.SUCCEEDED
        return StageResult(_STAGE, status, len(imported), tuple(issue_ids))
    except Exception as error:
        session.rollback()
        return StageResult(_STAGE, RunStatus.FAILED, len(imported), tuple(issue_ids), str(error))


__all__ = ["migrate_admin_log"]
