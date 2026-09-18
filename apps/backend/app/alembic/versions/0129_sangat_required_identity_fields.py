"""Require a first name and family name on every sangat person.

v1 treated these as mandatory; v2 left the columns nullable. The upgrade repairs
blank family names from ``middle_name`` or ``first_name`` and then enforces the
constraint. Rows with no usable source value still abort the upgrade.

Gender is deliberately excluded. 0115 maps the retired v1 codes ``O`` and ``U``
to NULL, so a migrated database legitimately holds people with no gender. It is
required at the API boundary for new and edited records instead.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from typing import Any, Iterator

import sqlalchemy as sa
from alembic import op

from app.core.time import utc_now
from app.models.base import new_uuid


def _repair_blank_last_names(bind: Any) -> None:
    audit_table = sa.table(
        "audit_log",
        sa.column("id", sa.String()),
        sa.column("created_by", sa.String()),
        sa.column("created_at", sa.DateTime()),
        sa.column("updated_by", sa.String()),
        sa.column("updated_at", sa.DateTime()),
        sa.column("entity_type", sa.String()),
        sa.column("entity_id", sa.String()),
        sa.column("centre_id", sa.String()),
        sa.column("action", sa.String()),
        sa.column("event_class", sa.String()),
        sa.column("source", sa.String()),
        sa.column("schema_version", sa.Integer()),
        sa.column("field", sa.String()),
        sa.column("old_value", sa.String()),
        sa.column("new_value", sa.String()),
        sa.column("reason", sa.String()),
        sa.column("redaction_policy", sa.String()),
    )
    rows = bind.execute(
        sa.text(
            """
            SELECT id, centre_id, first_name, middle_name, last_name
            FROM sangat
            WHERE last_name IS NULL OR TRIM(last_name) = ''
            ORDER BY id
            """
        )
    ).mappings()
    for row in rows:
        middle_name = str(row["middle_name"] or "").strip()
        first_name = str(row["first_name"] or "").strip()
        derived_name = middle_name or first_name
        if not derived_name:
            continue
        now = utc_now()
        bind.execute(
            sa.text(
                """
                UPDATE sangat
                SET last_name = :last_name, updated_by = :updated_by, updated_at = :updated_at
                WHERE id = :id
                """
            ),
            {
                "id": row["id"],
                "last_name": derived_name,
                "updated_by": "system",
                "updated_at": now,
            },
        )
        source = "middle_name" if middle_name else "first_name"
        bind.execute(
            sa.insert(audit_table).values(
                id=new_uuid(),
                created_by="system",
                created_at=now,
                updated_by="system",
                updated_at=now,
                entity_type="sangat",
                entity_id=row["id"],
                centre_id=row["centre_id"],
                action="sangat.last_name.system_repair",
                event_class="SYSTEM_IMPORT",
                source="SYSTEM",
                schema_version=1,
                field="last_name",
                old_value=json.dumps(row["last_name"]),
                new_value=json.dumps(derived_name),
                reason=f"Derived from {source}.",
                redaction_policy="security-v2",
            )
        )


revision = "0129_sangat_required_identity_fields"
down_revision = "0128_rotation_cycle_open_uniqueness"
branch_labels = None
depends_on = None

MAX_LISTED_ROWS = 20
REQUIRED_COLUMNS = (
    ("first_name", sa.String(length=100)),
    ("last_name", sa.String(length=255)),
)


def _blank_rows(bind: Any) -> list[str]:
    predicate = " OR ".join(f"{name} IS NULL OR TRIM({name}) = ''" for name, _ in REQUIRED_COLUMNS)
    rows = bind.execute(
        sa.text(f"SELECT id, first_name, last_name FROM sangat WHERE {predicate}")
    ).all()
    return [f"{row[0]} ({row[1] or 'no first name'} {row[2] or 'no family name'})" for row in rows]


def _saved_triggers(bind: Any) -> list[str]:
    """SQLite table rebuilds invalidate triggers that name the rebuilt table."""
    rows = bind.execute(
        sa.text("SELECT sql FROM sqlite_master WHERE type = 'trigger' AND sql IS NOT NULL")
    ).all()
    return [str(row[0]) for row in rows]


def _drop_all_triggers(bind: Any) -> None:
    preparer = bind.dialect.identifier_preparer
    rows = bind.execute(sa.text("SELECT name FROM sqlite_master WHERE type = 'trigger'")).all()
    for row in rows:
        bind.exec_driver_sql(f"DROP TRIGGER IF EXISTS {preparer.quote(row[0])}")


@contextmanager
def _sqlite_foreign_keys_disabled(bind: Any) -> Iterator[None]:
    """Temporarily disable SQLite FKs for Alembic's table recreation."""
    if bind.dialect.name != "sqlite":
        yield
        return

    previously_enabled = bool(bind.exec_driver_sql("PRAGMA foreign_keys").scalar())
    if previously_enabled:
        bind.exec_driver_sql("PRAGMA foreign_keys = OFF")
    try:
        yield
    finally:
        if previously_enabled:
            bind.exec_driver_sql("PRAGMA foreign_keys = ON")


def _set_nullable(nullable: bool) -> None:
    bind = op.get_bind()
    triggers: list[str] = []
    if bind.dialect.name == "sqlite":
        triggers = _saved_triggers(bind)
        _drop_all_triggers(bind)

    try:
        with _sqlite_foreign_keys_disabled(bind):
            with op.batch_alter_table("sangat") as batch:
                for name, column_type in REQUIRED_COLUMNS:
                    batch.alter_column(name, existing_type=column_type, nullable=nullable)
    finally:
        for statement in triggers:
            bind.exec_driver_sql(statement)


def upgrade() -> None:
    bind = op.get_bind()
    _repair_blank_last_names(bind)
    blank = _blank_rows(bind)
    if blank:
        listed = "; ".join(blank[:MAX_LISTED_ROWS])
        more = (
            "" if len(blank) <= MAX_LISTED_ROWS else f" (and {len(blank) - MAX_LISTED_ROWS} more)"
        )
        raise RuntimeError(
            f"0129 cannot require sangat names while {len(blank)} row(s) are blank. "
            f"Set a first name and family name on: {listed}{more}"
        )
    _set_nullable(False)


def downgrade() -> None:
    _set_nullable(True)
