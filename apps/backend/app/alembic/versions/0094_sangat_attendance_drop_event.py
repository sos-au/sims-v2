"""Make Sangat attendance unique per centre and date.

Revision ID: 0094_sangat_attendance_drop_event
Revises: 0093_hosted_guest_temporary_subjects

The event link is not part of a congregation headcount. The downgrade restores
the original non-null column only when the table is empty; it cannot restore
event values that this migration removes.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect, text

revision = "0094_sangat_attendance_drop_event"
down_revision = "0093_hosted_guest_temporary_subjects"
branch_labels = None
depends_on = None

_TABLE = "sangat_attendance"
_OLD_UNIQUE = "uq_sangat_attendance_event_date"
_NEW_UNIQUE = "uq_sangat_attendance_centre_date"
_EVENT_INDEX = "ix_sangat_attendance_event"
_SCOPE_TRIGGERS = (
    "trg_sangat_attendance_centre_insert",
    "trg_sangat_attendance_centre_update",
    "trg_event_centre_attendance_update",
)
_UPDATED_AT_TRIGGERS = (
    "trg_sangat_attendance_updated_at",
    "trg_sangat_attendance_updated_at_not_null",
)


def _has_column(bind, name: str) -> bool:
    return any(column.get("name") == name for column in inspect(bind).get_columns(_TABLE))


def _event_foreign_key(bind) -> str | None:
    for foreign_key in inspect(bind).get_foreign_keys(_TABLE):
        if foreign_key.get("referred_table") == "event" and foreign_key.get(
            "constrained_columns"
        ) == ["event_id"]:
            return foreign_key.get("name")
    return None


def _assert_no_centre_day_duplicates(bind) -> None:
    duplicates = bind.execute(
        text(
            "SELECT COUNT(*) FROM (SELECT centre_id, attendance_date "
            "FROM sangat_attendance GROUP BY centre_id, attendance_date "
            "HAVING COUNT(*) > 1) AS clashes"
        )
    ).scalar_one()
    if duplicates:
        raise RuntimeError(
            "Cannot enforce one headcount per centre and date: "
            f"{duplicates} centre/date group(s) need reconciliation"
        )


def _assert_event_scope_is_valid(bind) -> None:
    invalid = bind.execute(
        text(
            "SELECT COUNT(*) FROM sangat_attendance attendance "
            "LEFT JOIN event ON event.id = attendance.event_id "
            "WHERE event.id IS NULL OR attendance.centre_id <> event.centre_id"
        )
    ).scalar_one()
    if invalid:
        raise RuntimeError(
            "Cannot drop Sangat attendance event links: "
            f"{invalid} row(s) have missing or mismatched event scope"
        )


def _assert_downgrade_has_no_rows(bind) -> None:
    rows = bind.execute(text("SELECT COUNT(*) FROM sangat_attendance")).scalar_one()
    if rows:
        raise RuntimeError(
            "Cannot downgrade Sangat attendance while rows exist: "
            f"{rows} row(s) cannot have their event links restored"
        )


def _drop_triggers(names: tuple[str, ...]) -> None:
    bind = op.get_bind()
    quote = "`" if bind.dialect.name == "mysql" else '"'
    for name in names:
        op.execute(f"DROP TRIGGER IF EXISTS {quote}{name}{quote}")


def _restore_sqlite_updated_at_triggers() -> None:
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


def _restore_scope_triggers_after_failure(bind) -> None:
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parent / "0051_sangat_attendance_centre.py"
    spec = importlib.util.spec_from_file_location("sangat_attendance_centre_0051", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("Cannot load 0051_sangat_attendance_centre for recovery")
    base = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(base)
    base._create_scope_triggers(bind)


def upgrade() -> None:
    bind = op.get_bind()
    if not _has_column(bind, "event_id"):
        return
    _assert_no_centre_day_duplicates(bind)
    _assert_event_scope_is_valid(bind)
    _drop_triggers(_SCOPE_TRIGGERS)

    if bind.dialect.name == "mysql":
        foreign_key = _event_foreign_key(bind)
        if foreign_key:
            op.drop_constraint(foreign_key, _TABLE, type_="foreignkey")

    try:
        with op.batch_alter_table(_TABLE) as batch:
            batch.drop_constraint(_OLD_UNIQUE, type_="unique")
            batch.drop_index(_EVENT_INDEX)
            batch.drop_column("event_id")
            batch.create_unique_constraint(_NEW_UNIQUE, ["centre_id", "attendance_date"])
    except Exception:
        if bind.dialect.name == "mysql" and _has_column(bind, "event_id"):
            _restore_scope_triggers_after_failure(bind)
        raise

    if bind.dialect.name == "sqlite":
        _restore_sqlite_updated_at_triggers()


def downgrade() -> None:
    bind = op.get_bind()
    if _has_column(bind, "event_id"):
        return
    _assert_downgrade_has_no_rows(bind)

    with op.batch_alter_table(_TABLE) as batch:
        batch.drop_constraint(_NEW_UNIQUE, type_="unique")
        batch.add_column(sa.Column("event_id", sa.String(36), nullable=False))
        batch.create_index(_EVENT_INDEX, ["event_id"])
        batch.create_foreign_key("fk_sangat_attendance_event", "event", ["event_id"], ["id"])
        batch.create_unique_constraint(_OLD_UNIQUE, ["event_id", "attendance_date"])

    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parent / "0051_sangat_attendance_centre.py"
    spec = importlib.util.spec_from_file_location("sangat_attendance_centre_0051", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("Cannot load 0051_sangat_attendance_centre for downgrade")
    base = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(base)
    base._create_scope_triggers(bind)

    if bind.dialect.name == "sqlite":
        _restore_sqlite_updated_at_triggers()
