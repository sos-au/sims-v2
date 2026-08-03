"""Make database update timestamps authoritative.

SQLite keeps existing UTC datetime text representation. Its ``STRFTIME``
``'now'`` value is UTC, so triggers replace caller-supplied timestamps without
changing column types in this bounded integrity revision.
Strict triggers use whole-second precision to match existing ``DATETIME``
columns; downgrade restores the fractional precision from revision 0041.

Revision ID: 0049_updated_at_authority
Revises: 0048_seva_demand_integrity
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0049_updated_at_authority"
down_revision = "0048_seva_demand_integrity"
branch_labels = None
depends_on = None

_TABLES_WITHOUT_PREVIOUS_UPDATED_AT_TRIGGER = frozenset({"seva_demand"})


def _tables_with_updated_at(bind) -> list[str]:
    inspector = sa.inspect(bind)
    tables: list[str] = []
    for table in sorted(inspector.get_table_names()):
        columns = inspector.get_columns(table)
        if not any(column["name"] == "updated_at" for column in columns):
            continue
        primary_key = inspector.get_pk_constraint(table).get("constrained_columns") or []
        if primary_key != ["id"]:
            raise RuntimeError(f"updated_at trigger requires single id key on {table}")
        tables.append(table)
    return tables


def _quote(identifier: str, dialect: str) -> str:
    if dialect == "mysql":
        return f"`{identifier.replace('`', '``')}`"
    return f'"{identifier.replace(chr(34), chr(34) * 2)}"'


def _trigger_name(table: str) -> str:
    return f"trg_{table}_updated_at"


def _null_trigger_name(table: str) -> str:
    return f"trg_{table}_updated_at_not_null"


def _sqlite_null_trigger(table: str) -> str:
    quoted_table = _quote(table, "sqlite")
    quoted_trigger = _quote(_null_trigger_name(table), "sqlite")
    return (
        f"CREATE TRIGGER IF NOT EXISTS {quoted_trigger} "
        f'BEFORE UPDATE OF "updated_at" ON {quoted_table} '
        'FOR EACH ROW WHEN NEW."updated_at" IS NULL BEGIN '
        "SELECT RAISE(ABORT, 'updated_at cannot be NULL'); END"
    )


def _sqlite_trigger(table: str, *, strict: bool) -> str:
    quoted_table = _quote(table, "sqlite")
    quoted_trigger = _quote(_trigger_name(table), "sqlite")
    precision = "%Y-%m-%d %H:%M:%S" if strict else "%Y-%m-%d %H:%M:%f"
    now_expression = f"STRFTIME('{precision}', 'now')"
    when = (
        f'NEW."updated_at" IS NOT {now_expression}'
        if strict
        else 'NEW."updated_at" = OLD."updated_at"'
    )
    # SQLite has no portable BEFORE UPDATE assignment to NEW.updated_at. The
    # AFTER trigger rewrites the row and compares against generated UTC time to
    # avoid a recursive second rewrite.
    return (
        f"CREATE TRIGGER IF NOT EXISTS {quoted_trigger} AFTER UPDATE ON {quoted_table} "
        f"FOR EACH ROW WHEN {when} BEGIN "
        f'UPDATE {quoted_table} SET "updated_at" = {now_expression} '
        'WHERE "id" = NEW."id"; END'
    )


def _mysql_trigger(table: str, *, strict: bool) -> str:
    quoted_table = _quote(table, "mysql")
    quoted_trigger = _quote(_trigger_name(table), "mysql")
    if strict:
        assignment = (
            "IF NEW.`updated_at` IS NULL THEN "
            "SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'updated_at cannot be NULL'; "
            "END IF; SET NEW.`updated_at` = UTC_TIMESTAMP();"
        )
    else:
        assignment = (
            "IF NEW.`updated_at` = OLD.`updated_at` THEN "
            "SET NEW.`updated_at` = UTC_TIMESTAMP(6); END IF;"
        )
    return (
        f"CREATE TRIGGER {quoted_trigger} BEFORE UPDATE ON {quoted_table} "
        f"FOR EACH ROW BEGIN {assignment} END"
    )


def _apply(*, strict: bool) -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name
    if dialect not in {"sqlite", "mysql"}:
        raise RuntimeError(f"updated_at integrity is not implemented for {dialect}")
    tables = _tables_with_updated_at(bind)
    if dialect == "mysql":
        for table in tables:
            trigger = _trigger_name(table)
            if len(trigger) > 64:
                raise RuntimeError(f"updated_at trigger name exceeds MySQL limit for {table}")

    # Validate every trigger name before replacing any existing trigger.
    for table in tables:
        trigger = _trigger_name(table)
        op.execute(f"DROP TRIGGER IF EXISTS {_quote(trigger, dialect)}")
        if dialect == "sqlite":
            null_trigger = _null_trigger_name(table)
            op.execute(f"DROP TRIGGER IF EXISTS {_quote(null_trigger, dialect)}")
            if strict:
                op.execute(_sqlite_null_trigger(table))
                op.execute(_sqlite_trigger(table, strict=True))
            elif table not in _TABLES_WITHOUT_PREVIOUS_UPDATED_AT_TRIGGER:
                op.execute(_sqlite_trigger(table, strict=False))
        else:
            if strict or table not in _TABLES_WITHOUT_PREVIOUS_UPDATED_AT_TRIGGER:
                op.execute(_mysql_trigger(table, strict=strict))


def upgrade() -> None:
    _apply(strict=True)


def downgrade() -> None:
    _apply(strict=False)
