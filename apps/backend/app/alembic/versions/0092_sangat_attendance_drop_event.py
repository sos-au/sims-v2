"""Make sangat attendance unique per centre and date, and drop the event link.

Revision ID: 0092_sangat_attendance_drop_event
Revises: 0091_id_card_placeholder_photos

Plan 100. A congregation headcount belongs to a centre and a date. The event
column, its foreign key, its index and the centre-scope triggers from
0051_sangat_attendance_centre are removed.

The downgrade restores structure only. Dropped event values are not recoverable.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect, text

revision = "0092_sangat_attendance_drop_event"
down_revision = "0091_id_card_placeholder_photos"
branch_labels = None
depends_on = None

_TABLE = "sangat_attendance"
_OLD_UNIQUE = "uq_sangat_attendance_event_date"
_NEW_UNIQUE = "uq_sangat_attendance_centre_date"
_EVENT_INDEX = "ix_sangat_attendance_event"
_EVENT_FK = "fk_sangat_attendance_event"
_SCOPE_TRIGGERS = (
    "trg_sangat_attendance_centre_insert",
    "trg_sangat_attendance_centre_update",
    # Attached to the event table, not to sangat_attendance.
    "trg_event_centre_attendance_update",
)
_UPDATED_AT_TRIGGERS = (
    "trg_sangat_attendance_updated_at",
    "trg_sangat_attendance_updated_at_not_null",
)


def _has_column(bind, name: str) -> bool:
    return any(column.get("name") == name for column in inspect(bind).get_columns(_TABLE))


def _assert_no_centre_day_duplicates(bind) -> None:
    """Refuse rather than lose a headcount the new constraint cannot hold."""
    duplicates = bind.execute(
        text(
            "SELECT COUNT(*) FROM (SELECT centre_id, attendance_date FROM sangat_attendance "
            "GROUP BY centre_id, attendance_date HAVING COUNT(*) > 1) AS clashes"
        )
    ).scalar_one()
    if duplicates:
        raise RuntimeError(
            f"Cannot enforce one headcount per centre and date: {duplicates} centre/date "
            "group(s) hold more than one row and need reconciliation"
        )


def _drop_triggers(names: tuple[str, ...]) -> None:
    dialect = op.get_bind().dialect.name
    quote = "`" if dialect == "mysql" else '"'
    for name in names:
        op.execute(f"DROP TRIGGER IF EXISTS {quote}{name}{quote}")


def _restore_sqlite_updated_at_triggers() -> None:
    """The SQLite table rebuild drops these; nothing fails loudly without them."""
    _drop_triggers(_UPDATED_AT_TRIGGERS)
    op.execute(
        'CREATE TRIGGER "trg_sangat_attendance_updated_at_not_null" '
        'BEFORE UPDATE OF "updated_at" ON "sangat_attendance" '
        'FOR EACH ROW WHEN NEW."updated_at" IS NULL BEGIN '
        "SELECT RAISE(ABORT, 'updated_at cannot be NULL'); END"
    )
    op.execute(
        'CREATE TRIGGER "trg_sangat_attendance_updated_at" '
        'AFTER UPDATE ON "sangat_attendance" FOR EACH ROW '
        "WHEN NEW.\"updated_at\" IS NOT STRFTIME('%Y-%m-%d %H:%M:%S', 'now') BEGIN "
        'UPDATE "sangat_attendance" SET "updated_at" = '
        "STRFTIME('%Y-%m-%d %H:%M:%S', 'now') "
        'WHERE "id" = NEW."id"; END'
    )


def upgrade() -> None:
    bind = op.get_bind()
    if not _has_column(bind, "event_id"):
        return
    _assert_no_centre_day_duplicates(bind)
    _drop_triggers(_SCOPE_TRIGGERS)

    with op.batch_alter_table(_TABLE) as batch:
        batch.drop_constraint(_OLD_UNIQUE, type_="unique")
        batch.drop_index(_EVENT_INDEX)
        batch.drop_column("event_id")
        batch.create_unique_constraint(_NEW_UNIQUE, ["centre_id", "attendance_date"])

    if bind.dialect.name == "sqlite":
        _restore_sqlite_updated_at_triggers()


def downgrade() -> None:
    """Structure only. Event values are gone and are not restored here."""
    bind = op.get_bind()
    if _has_column(bind, "event_id"):
        return

    with op.batch_alter_table(_TABLE) as batch:
        batch.drop_constraint(_NEW_UNIQUE, type_="unique")
        batch.add_column(sa.Column("event_id", sa.String(36), nullable=True))
        batch.create_index(_EVENT_INDEX, ["event_id"])
        batch.create_foreign_key(_EVENT_FK, "event", ["event_id"], ["id"])
        batch.create_unique_constraint(_OLD_UNIQUE, ["event_id", "attendance_date"])

    if bind.dialect.name == "sqlite":
        _restore_sqlite_updated_at_triggers()
