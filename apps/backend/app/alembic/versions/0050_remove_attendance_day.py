"""Make business_day the only attendance day key.

Revision ID: 0050_remove_attendance_day
Revises: 0049_updated_at_authority
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "0050_remove_attendance_day"
down_revision = "0049_updated_at_authority"
branch_labels = None
depends_on = None

_TABLE = "sevadar_attendance"
_ATTENDANCE_DAY = "attendance_day"
_BUSINESS_DAY_INDEX = "ix_sevadar_attendance_business_day"
_TRANSITIONAL_INDEXES = (
    "ix_sevadar_attendance_sevadar_day",
    "ix_sevadar_attendance_day_sevadar",
)


def _check_dialect(bind) -> str:
    dialect = bind.dialect.name
    if dialect not in {"sqlite", "mysql"}:
        raise RuntimeError(f"Attendance day migration is not implemented for {dialect}")
    return dialect


def _has_column(bind, name: str) -> bool:
    return any(column.get("name") == name for column in inspect(bind).get_columns(_TABLE))


def _has_index(bind, name: str) -> bool:
    return any(index.get("name") == name for index in inspect(bind).get_indexes(_TABLE))


def _drop_index_if_present(bind, name: str) -> None:
    if _has_index(bind, name):
        op.drop_index(name, table_name=_TABLE)


def _add_attendance_day(dialect: str) -> None:
    column = sa.Column(
        _ATTENDANCE_DAY,
        sa.Date(),
        sa.Computed("DATE(start_time)", persisted=False),
        nullable=True,
    )
    if dialect == "sqlite":
        with op.batch_alter_table(_TABLE, recreate="always") as batch_op:
            batch_op.add_column(column)
    else:
        op.add_column(_TABLE, column)


def _drop_attendance_day(dialect: str) -> None:
    if dialect == "sqlite":
        with op.batch_alter_table(_TABLE, recreate="always") as batch_op:
            batch_op.drop_column(_ATTENDANCE_DAY)
    else:
        op.drop_column(_TABLE, _ATTENDANCE_DAY)


def _restore_sqlite_triggers() -> None:
    op.execute(
        """CREATE TRIGGER IF NOT EXISTS "trg_attendance_provenance_required_insert"
        BEFORE INSERT ON "sevadar_attendance"
        WHEN NEW."capture_method" IS NULL OR NEW."provenance_confidence" IS NULL
        OR NEW."recorded_at" IS NULL BEGIN SELECT RAISE(ABORT,
        'attendance provenance is required'); END"""
    )
    op.execute(
        """CREATE TRIGGER IF NOT EXISTS "trg_attendance_provenance_required_update"
        BEFORE UPDATE OF "capture_method", "provenance_confidence", "recorded_at"
        ON "sevadar_attendance"
        WHEN NEW."capture_method" IS NULL OR NEW."provenance_confidence" IS NULL
        OR NEW."recorded_at" IS NULL BEGIN SELECT RAISE(ABORT,
        'attendance provenance is required'); END"""
    )
    op.execute(
        """CREATE TRIGGER IF NOT EXISTS "trg_sevadar_attendance_updated_at_not_null"
        BEFORE UPDATE OF "updated_at" ON "sevadar_attendance"
        FOR EACH ROW WHEN NEW."updated_at" IS NULL BEGIN
        SELECT RAISE(ABORT, 'updated_at cannot be NULL'); END"""
    )
    op.execute(
        """CREATE TRIGGER IF NOT EXISTS "trg_sevadar_attendance_updated_at"
        AFTER UPDATE ON "sevadar_attendance"
        FOR EACH ROW WHEN NEW."updated_at" IS NOT STRFTIME('%Y-%m-%d %H:%M:%S', 'now') BEGIN
        UPDATE "sevadar_attendance" SET "updated_at" =
        STRFTIME('%Y-%m-%d %H:%M:%S', 'now')
        WHERE "id" = NEW."id"; END"""
    )


def _create_transitional_indexes(bind) -> None:
    if not _has_index(bind, _TRANSITIONAL_INDEXES[0]):
        op.create_index(_TRANSITIONAL_INDEXES[0], _TABLE, ["sevadar_id", _ATTENDANCE_DAY])
    if not _has_index(bind, _TRANSITIONAL_INDEXES[1]):
        op.create_index(_TRANSITIONAL_INDEXES[1], _TABLE, [_ATTENDANCE_DAY, "sevadar_id"])


def upgrade() -> None:
    bind = op.get_bind()
    dialect = _check_dialect(bind)

    for name in _TRANSITIONAL_INDEXES:
        _drop_index_if_present(bind, name)
    if _has_column(bind, _ATTENDANCE_DAY):
        _drop_attendance_day(dialect)
    if not _has_index(bind, _BUSINESS_DAY_INDEX):
        op.create_index(_BUSINESS_DAY_INDEX, _TABLE, ["business_day"])
    if dialect == "sqlite":
        _restore_sqlite_triggers()


def downgrade() -> None:
    bind = op.get_bind()
    dialect = _check_dialect(bind)

    _drop_index_if_present(bind, _BUSINESS_DAY_INDEX)
    if not _has_column(bind, _ATTENDANCE_DAY):
        _add_attendance_day(dialect)
    _create_transitional_indexes(bind)
    if dialect == "sqlite":
        _restore_sqlite_triggers()
