"""Persist and enforce selected centre for Sangat attendance.

Revision ID: 0051_sangat_attendance_centre
Revises: 0050_remove_attendance_day
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect, text

revision = "0051_sangat_attendance_centre"
down_revision = "0050_remove_attendance_day"
branch_labels = None
depends_on = None

_TABLE = "sangat_attendance"
_COLUMN = "centre_id"
_INDEX = "ix_sangat_attendance_centre_id"
_FOREIGN_KEY = "fk_sangat_attendance_centre"
_ATTENDANCE_INSERT_TRIGGER = "trg_sangat_attendance_centre_insert"
_ATTENDANCE_UPDATE_TRIGGER = "trg_sangat_attendance_centre_update"
_EVENT_UPDATE_TRIGGER = "trg_event_centre_attendance_update"


def _has_column(bind) -> bool:
    return any(item.get("name") == _COLUMN for item in inspect(bind).get_columns(_TABLE))


def _has_index(bind) -> bool:
    return any(item.get("name") == _INDEX for item in inspect(bind).get_indexes(_TABLE))


def _has_foreign_key(bind) -> bool:
    return any(
        item.get("name") == _FOREIGN_KEY
        or (item.get("referred_table") == "centre" and item.get("constrained_columns") == [_COLUMN])
        for item in inspect(bind).get_foreign_keys(_TABLE)
    )


def _validate_and_backfill(bind) -> None:
    bind.execute(
        text(
            "UPDATE sangat_attendance "
            "SET centre_id = (SELECT event.centre_id FROM event "
            "WHERE event.id = sangat_attendance.event_id) "
            "WHERE centre_id IS NULL"
        )
    )
    invalid = int(
        bind.execute(
            text(
                "SELECT COUNT(*) FROM sangat_attendance attendance "
                "LEFT JOIN event ON event.id = attendance.event_id "
                "WHERE attendance.centre_id IS NULL "
                "OR event.id IS NULL "
                "OR attendance.centre_id <> event.centre_id"
            )
        ).scalar_one()
    )
    if invalid:
        raise RuntimeError(
            "Cannot enforce Sangat attendance centre scope: "
            f"{invalid} row(s) do not match their event centre"
        )


def _restore_sqlite_updated_at_trigger() -> None:
    op.execute('DROP TRIGGER IF EXISTS "trg_sangat_attendance_updated_at"')
    op.execute('DROP TRIGGER IF EXISTS "trg_sangat_attendance_updated_at_not_null"')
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


def _drop_scope_triggers(bind) -> None:
    dialect = bind.dialect.name
    quote = "`" if dialect == "mysql" else '"'
    for name in (_ATTENDANCE_INSERT_TRIGGER, _ATTENDANCE_UPDATE_TRIGGER, _EVENT_UPDATE_TRIGGER):
        op.execute(f"DROP TRIGGER IF EXISTS {quote}{name}{quote}")


def _create_sqlite_scope_triggers() -> None:
    op.execute(
        f'''CREATE TRIGGER "{_ATTENDANCE_INSERT_TRIGGER}"
        BEFORE INSERT ON "{_TABLE}" FOR EACH ROW
        WHEN NOT EXISTS (
            SELECT 1 FROM "event"
            WHERE "event"."id" = NEW."event_id"
            AND "event"."centre_id" = NEW."centre_id"
        ) BEGIN
            SELECT RAISE(ABORT, 'attendance centre must match event centre');
        END'''
    )
    op.execute(
        f'''CREATE TRIGGER "{_ATTENDANCE_UPDATE_TRIGGER}"
        BEFORE UPDATE OF "centre_id", "event_id" ON "{_TABLE}"
        FOR EACH ROW
        WHEN NOT EXISTS (
            SELECT 1 FROM "event"
            WHERE "event"."id" = NEW."event_id"
            AND "event"."centre_id" = NEW."centre_id"
        ) BEGIN
            SELECT RAISE(ABORT, 'attendance centre must match event centre');
        END'''
    )
    op.execute(
        f'''CREATE TRIGGER "{_EVENT_UPDATE_TRIGGER}"
        BEFORE UPDATE OF "centre_id" ON "event" FOR EACH ROW
        WHEN EXISTS (
            SELECT 1 FROM "{_TABLE}"
            WHERE "{_TABLE}"."event_id" = OLD."id"
            AND "{_TABLE}"."centre_id" <> NEW."centre_id"
        ) BEGIN
            SELECT RAISE(ABORT, 'attendance centre cannot change with event centre');
        END'''
    )


def _create_mysql_scope_triggers() -> None:
    op.execute(
        f"""CREATE TRIGGER `{_ATTENDANCE_INSERT_TRIGGER}`
        BEFORE INSERT ON `{_TABLE}` FOR EACH ROW BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM `event`
                WHERE `event`.`id` = NEW.`event_id`
                AND `event`.`centre_id` = NEW.`centre_id`
            ) THEN
                SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'attendance centre must match event centre';
            END IF;
        END"""
    )
    op.execute(
        f"""CREATE TRIGGER `{_ATTENDANCE_UPDATE_TRIGGER}`
        BEFORE UPDATE ON `{_TABLE}` FOR EACH ROW BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM `event`
                WHERE `event`.`id` = NEW.`event_id`
                AND `event`.`centre_id` = NEW.`centre_id`
            ) THEN
                SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'attendance centre must match event centre';
            END IF;
        END"""
    )
    op.execute(
        f"""CREATE TRIGGER `{_EVENT_UPDATE_TRIGGER}`
        BEFORE UPDATE ON `event` FOR EACH ROW BEGIN
            IF EXISTS (
                SELECT 1 FROM `{_TABLE}`
                WHERE `{_TABLE}`.`event_id` = OLD.`id`
                AND `{_TABLE}`.`centre_id` <> NEW.`centre_id`
            ) THEN
                SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'attendance centre cannot change with event centre';
            END IF;
        END"""
    )


def _create_scope_triggers(bind) -> None:
    _drop_scope_triggers(bind)
    if bind.dialect.name == "sqlite":
        _create_sqlite_scope_triggers()
    elif bind.dialect.name == "mysql":
        _create_mysql_scope_triggers()
    else:
        raise RuntimeError(
            f"Sangat attendance centre integrity is not implemented for {bind.dialect.name}"
        )


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name not in {"sqlite", "mysql"}:
        raise RuntimeError(
            f"Sangat attendance centre integrity is not implemented for {bind.dialect.name}"
        )

    if not _has_column(bind):
        op.add_column(_TABLE, sa.Column(_COLUMN, sa.String(36), nullable=True))
    _validate_and_backfill(bind)

    if bind.dialect.name == "sqlite":
        if not _has_foreign_key(bind):
            with op.batch_alter_table(_TABLE, recreate="always") as batch_op:
                batch_op.alter_column(_COLUMN, existing_type=sa.String(36), nullable=False)
                batch_op.create_foreign_key(_FOREIGN_KEY, "centre", [_COLUMN], ["id"])
    else:
        if not _has_foreign_key(bind):
            op.alter_column(_TABLE, _COLUMN, existing_type=sa.String(36), nullable=False)
            op.create_foreign_key(_FOREIGN_KEY, _TABLE, "centre", [_COLUMN], ["id"])

    if not _has_index(bind):
        op.create_index(_INDEX, _TABLE, [_COLUMN])
    if bind.dialect.name == "sqlite":
        _restore_sqlite_updated_at_trigger()
    _create_scope_triggers(bind)


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name not in {"sqlite", "mysql"}:
        raise RuntimeError(
            f"Sangat attendance centre integrity is not implemented for {bind.dialect.name}"
        )

    _drop_scope_triggers(bind)
    if _has_index(bind):
        op.drop_index(_INDEX, table_name=_TABLE)
    if _has_column(bind):
        if bind.dialect.name == "sqlite":
            with op.batch_alter_table(_TABLE, recreate="always") as batch_op:
                if _has_foreign_key(bind):
                    batch_op.drop_constraint(_FOREIGN_KEY, type_="foreignkey")
                batch_op.drop_column(_COLUMN)
            _restore_sqlite_updated_at_trigger()
        else:
            if _has_foreign_key(bind):
                op.drop_constraint(_FOREIGN_KEY, _TABLE, type_="foreignkey")
            op.drop_column(_TABLE, _COLUMN)
