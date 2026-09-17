"""Require a first name and family name on every sangat person.

v1 treated these as mandatory; v2 left the columns nullable. The upgrade
refuses to run while any row would violate the constraint rather than inventing
a name for a real person — the failure names every offending row so the
operator can correct the data first.

Gender is deliberately excluded. 0115 maps the retired v1 codes ``O`` and ``U``
to NULL, so a migrated database legitimately holds people with no gender. It is
required at the API boundary for new and edited records instead.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator

import sqlalchemy as sa
from alembic import op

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
    blank = _blank_rows(op.get_bind())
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
