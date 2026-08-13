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
_CENTRE_INDEX = "ix_sangat_attendance_centre_id"
_DATE_INDEX = "ix_sangat_attendance_date"
_COUNT_CHECK = "ck_sangat_attendance_counts_non_negative"
_MYSQL_BACKUP_TABLE = "sangat_attendance_event_backup_0094"
_SCOPE_TRIGGERS = (
    "trg_sangat_attendance_centre_insert",
    "trg_sangat_attendance_centre_update",
    "trg_event_centre_attendance_update",
)
_UPDATED_AT_TRIGGERS = (
    "trg_sangat_attendance_updated_at",
    "trg_sangat_attendance_updated_at_not_null",
)
_MIGRATION_GUARDS = (
    "trg_sangat_attendance_migration_guard_insert_0094",
    "trg_sangat_attendance_migration_guard_update_0094",
    "trg_sangat_attendance_migration_guard_delete_0094",
)


def _has_column(bind, name: str) -> bool:
    return any(column.get("name") == name for column in inspect(bind).get_columns(_TABLE))


def _has_unique(bind, name: str) -> bool:
    return any(item.get("name") == name for item in inspect(bind).get_unique_constraints(_TABLE))


def _has_index(bind, name: str) -> bool:
    return any(item.get("name") == name for item in inspect(bind).get_indexes(_TABLE))


def _has_table(bind, name: str) -> bool:
    return inspect(bind).has_table(name)


def _trigger_names(bind, table_name: str = _TABLE) -> set[str]:
    if bind.dialect.name == "sqlite":
        rows = bind.execute(
            text(
                "SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = :table_name"
            ),
            {"table_name": table_name},
        )
    elif bind.dialect.name == "mysql":
        rows = bind.execute(
            text(
                "SELECT TRIGGER_NAME FROM information_schema.TRIGGERS "
                "WHERE TRIGGER_SCHEMA = DATABASE() AND EVENT_OBJECT_TABLE = :table_name"
            ),
            {"table_name": table_name},
        )
    else:
        raise RuntimeError(
            f"Sangat attendance trigger checks are not implemented for {bind.dialect.name}"
        )
    return {row[0] for row in rows}


def _looks_like_target_schema(bind) -> bool:
    return not _has_column(bind, "event_id") and _has_unique(bind, _NEW_UNIQUE)


def _has_target_schema(bind) -> bool:
    columns = {item["name"]: item for item in inspect(bind).get_columns(_TABLE)}
    foreign_keys = inspect(bind).get_foreign_keys(_TABLE)
    checks = inspect(bind).get_check_constraints(_TABLE)
    return (
        _looks_like_target_schema(bind)
        and columns.get("centre_id", {}).get("nullable") is False
        and columns.get("attendance_date", {}).get("nullable") is False
        and _has_unique(bind, _NEW_UNIQUE)
        and _has_index(bind, _CENTRE_INDEX)
        and any(
            item.get("referred_table") == "centre"
            and item.get("constrained_columns") == ["centre_id"]
            for item in foreign_keys
        )
        and any(item.get("name") == _COUNT_CHECK for item in checks)
        and not _has_index(bind, _EVENT_INDEX)
        and not _event_foreign_key(bind)
    )


def _has_legacy_schema(bind) -> bool:
    columns = {item["name"]: item for item in inspect(bind).get_columns(_TABLE)}
    attendance_triggers = _trigger_names(bind)
    event_triggers = _trigger_names(bind, "event")
    required_updated_at = (
        {_UPDATED_AT_TRIGGERS[0]} if bind.dialect.name == "mysql" else set(_UPDATED_AT_TRIGGERS)
    )
    return (
        columns.get("event_id", {}).get("nullable") is False
        and columns.get("centre_id", {}).get("nullable") is False
        and columns.get("attendance_date", {}).get("nullable") is False
        and _has_unique(bind, _OLD_UNIQUE)
        and not _has_unique(bind, _NEW_UNIQUE)
        and _has_index(bind, _EVENT_INDEX)
        and _has_index(bind, _CENTRE_INDEX)
        and _has_index(bind, _DATE_INDEX)
        and _event_foreign_key(bind) is not None
        and _centre_foreign_key(bind) is not None
        and _has_count_check(bind)
        and set(_SCOPE_TRIGGERS[:2]) <= attendance_triggers
        and _SCOPE_TRIGGERS[2] in event_triggers
        and required_updated_at <= attendance_triggers
    )


def _event_foreign_key(bind) -> str | None:
    for foreign_key in inspect(bind).get_foreign_keys(_TABLE):
        if foreign_key.get("referred_table") == "event" and foreign_key.get(
            "constrained_columns"
        ) == ["event_id"]:
            return foreign_key.get("name")
    return None


def _centre_foreign_key(bind) -> str | None:
    for foreign_key in inspect(bind).get_foreign_keys(_TABLE):
        if foreign_key.get("referred_table") == "centre" and foreign_key.get(
            "constrained_columns"
        ) == ["centre_id"]:
            return foreign_key.get("name")
    return None


def _has_count_check(bind) -> bool:
    return any(
        item.get("name") == _COUNT_CHECK for item in inspect(bind).get_check_constraints(_TABLE)
    )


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
            "SELECT COUNT(*) FROM sangat_attendance "
            "LEFT JOIN event ON event.id = sangat_attendance.event_id "
            "WHERE event.id IS NULL OR sangat_attendance.centre_id <> event.centre_id"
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


def _drop_migration_guards() -> None:
    _drop_triggers(_MIGRATION_GUARDS)


def _create_migration_guards(bind) -> None:
    _drop_migration_guards()
    if bind.dialect.name == "sqlite":
        for name, operation in zip(
            _MIGRATION_GUARDS,
            ("INSERT", "UPDATE", "DELETE"),
            strict=True,
        ):
            op.execute(
                f'CREATE TRIGGER "{name}" BEFORE {operation} ON "{_TABLE}" '
                "FOR EACH ROW BEGIN "
                "SELECT RAISE(ABORT, 'Sangat attendance migration in progress'); END"
            )
        return
    if bind.dialect.name == "mysql":
        for name, operation in zip(
            _MIGRATION_GUARDS,
            ("INSERT", "UPDATE", "DELETE"),
            strict=True,
        ):
            op.execute(
                f"CREATE TRIGGER `{name}` BEFORE {operation} ON `{_TABLE}` "
                "FOR EACH ROW BEGIN "
                "SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = "
                "'Sangat attendance migration in progress'; END"
            )
        return
    raise RuntimeError(
        f"Sangat attendance migration guards are not implemented for {bind.dialect.name}"
    )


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


def _restore_mysql_updated_at_trigger() -> None:
    name = _UPDATED_AT_TRIGGERS[0]
    op.execute(f"DROP TRIGGER IF EXISTS `{name}`")
    op.execute(
        "CREATE TRIGGER `trg_sangat_attendance_updated_at` "
        "BEFORE UPDATE ON `sangat_attendance` FOR EACH ROW BEGIN "
        "IF NEW.`updated_at` IS NULL THEN "
        "SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'updated_at cannot be NULL'; "
        "END IF; SET NEW.`updated_at` = UTC_TIMESTAMP(); END"
    )


def _restore_updated_at_authority(bind) -> None:
    if bind.dialect.name == "sqlite":
        _restore_sqlite_updated_at_triggers()
    elif bind.dialect.name == "mysql":
        _restore_mysql_updated_at_trigger()
    else:
        raise RuntimeError(
            f"Sangat attendance timestamp checks are not implemented for {bind.dialect.name}"
        )


def _repair_target_schema(bind) -> None:
    _drop_triggers(_SCOPE_TRIGGERS)
    if _has_index(bind, _EVENT_INDEX):
        op.drop_index(_EVENT_INDEX, table_name=_TABLE)
    columns = {item["name"]: item for item in inspect(bind).get_columns(_TABLE)}
    if "centre_id" not in columns or "attendance_date" not in columns:
        raise RuntimeError("Sangat attendance target schema is missing required columns")
    needs_centre_fk = _centre_foreign_key(bind) is None
    needs_count_check = not _has_count_check(bind)
    needs_date_not_null = columns["attendance_date"].get("nullable") is not False
    if bind.dialect.name == "sqlite":
        if (
            columns["centre_id"].get("nullable") is not False
            or needs_date_not_null
            or needs_centre_fk
            or needs_count_check
        ):
            with op.batch_alter_table(_TABLE, recreate="always") as batch:
                batch.alter_column("centre_id", existing_type=sa.String(36), nullable=False)
                batch.alter_column("attendance_date", existing_type=sa.Date(), nullable=False)
                if needs_centre_fk:
                    batch.create_foreign_key(
                        "fk_sangat_attendance_centre", "centre", ["centre_id"], ["id"]
                    )
                if needs_count_check:
                    batch.create_check_constraint(
                        _COUNT_CHECK,
                        "cars >= 0 AND adults_main_hall >= 0 AND adults_family_area >= 0 "
                        "AND children_family_area >= 0 AND children_story_time >= 0 "
                        "AND children_life_talk >= 0 AND sangat_in_buses >= 0",
                    )
    elif bind.dialect.name == "mysql":
        if columns["centre_id"].get("nullable") is not False:
            op.alter_column(_TABLE, "centre_id", existing_type=sa.String(36), nullable=False)
        if needs_date_not_null:
            op.alter_column(_TABLE, "attendance_date", existing_type=sa.Date(), nullable=False)
        if needs_centre_fk:
            op.create_foreign_key(
                "fk_sangat_attendance_centre", _TABLE, "centre", ["centre_id"], ["id"]
            )
        if needs_count_check:
            op.create_check_constraint(
                _COUNT_CHECK,
                _TABLE,
                "cars >= 0 AND adults_main_hall >= 0 AND adults_family_area >= 0 "
                "AND children_family_area >= 0 AND children_story_time >= 0 "
                "AND children_life_talk >= 0 AND sangat_in_buses >= 0",
            )
    else:
        raise RuntimeError(
            f"Sangat attendance target repair is not implemented for {bind.dialect.name}"
        )
    if not _has_index(bind, _CENTRE_INDEX):
        op.create_index(_CENTRE_INDEX, _TABLE, ["centre_id"])
    _restore_updated_at_authority(bind)
    triggers = _trigger_names(bind) | _trigger_names(bind, "event")
    if set(_SCOPE_TRIGGERS) & triggers:
        raise RuntimeError("Sangat attendance scope triggers remain after migration recovery")
    required_updated_at = (
        {_UPDATED_AT_TRIGGERS[0]} if bind.dialect.name == "mysql" else set(_UPDATED_AT_TRIGGERS)
    )
    if not required_updated_at <= triggers:
        raise RuntimeError("Sangat attendance updated_at authority is incomplete")


def _assert_target_schema_complete(bind) -> None:
    if not _has_target_schema(bind):
        raise RuntimeError("Sangat attendance target schema is incomplete after migration repair")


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


def _restore_legacy_schema_objects(bind) -> None:
    if not _has_table(bind, _MYSQL_BACKUP_TABLE):
        raise RuntimeError("Cannot recover Sangat attendance event links: backup is missing")
    _drop_migration_guards()
    _relock_mysql_migration_tables(bind)
    if not _has_column(bind, "event_id"):
        op.add_column(_TABLE, sa.Column("event_id", sa.String(36), nullable=True))
        _relock_mysql_migration_tables(bind)
    bind.execute(
        text(
            f"UPDATE {_TABLE} JOIN {_MYSQL_BACKUP_TABLE} "
            f"ON {_MYSQL_BACKUP_TABLE}.attendance_id = {_TABLE}.id "
            f"SET {_TABLE}.event_id = {_MYSQL_BACKUP_TABLE}.event_id"
        )
    )
    invalid = bind.execute(
        text(
            f"SELECT COUNT(*) FROM {_MYSQL_BACKUP_TABLE} "
            f"LEFT JOIN {_TABLE} ON {_TABLE}.id = {_MYSQL_BACKUP_TABLE}.attendance_id "
            f"WHERE {_TABLE}.id IS NULL OR {_TABLE}.event_id <> {_MYSQL_BACKUP_TABLE}.event_id"
        )
    ).scalar_one()
    if invalid:
        raise RuntimeError(
            f"Cannot recover Sangat attendance event links: {invalid} backup row(s) did not restore"
        )
    op.alter_column(_TABLE, "event_id", existing_type=sa.String(36), nullable=False)
    _relock_mysql_migration_tables(bind)
    if _has_unique(bind, _NEW_UNIQUE):
        op.drop_constraint(_NEW_UNIQUE, _TABLE, type_="unique")
        _relock_mysql_migration_tables(bind)
    if not _has_unique(bind, _OLD_UNIQUE):
        op.create_unique_constraint(_OLD_UNIQUE, _TABLE, ["event_id", "attendance_date"])
        _relock_mysql_migration_tables(bind)
    if not _has_index(bind, _EVENT_INDEX):
        op.create_index(_EVENT_INDEX, _TABLE, ["event_id"])
        _relock_mysql_migration_tables(bind)
    if _event_foreign_key(bind) is None:
        op.create_foreign_key("fk_sangat_attendance_event", _TABLE, "event", ["event_id"], ["id"])
        _relock_mysql_migration_tables(bind)
    _restore_scope_triggers_after_failure(bind)
    _relock_mysql_migration_tables(bind)
    _restore_updated_at_authority(bind)
    _relock_mysql_migration_tables(bind)
    if bind.dialect.name == "mysql":
        _lock_mysql_migration_tables(bind)
    op.drop_table(_MYSQL_BACKUP_TABLE)


def _create_mysql_backup(bind) -> None:
    if _has_table(bind, _MYSQL_BACKUP_TABLE):
        op.drop_table(_MYSQL_BACKUP_TABLE)
    op.create_table(
        _MYSQL_BACKUP_TABLE,
        sa.Column("attendance_id", sa.String(36), primary_key=True),
        sa.Column("event_id", sa.String(36), nullable=False),
    )


def _populate_mysql_backup(bind) -> None:
    bind.execute(
        text(
            f"INSERT INTO {_MYSQL_BACKUP_TABLE} (attendance_id, event_id) "
            "SELECT id, event_id FROM sangat_attendance"
        )
    )


def _lock_mysql_migration_tables(bind, *, include_backup: bool = True) -> None:
    backup = f", `{_MYSQL_BACKUP_TABLE}` WRITE" if include_backup else ""
    bind.execute(text(f"LOCK TABLES `{_TABLE}` WRITE, `event` READ, `centre` READ{backup}"))


def _relock_mysql_migration_tables(bind) -> None:
    if bind.dialect.name == "mysql":
        _lock_mysql_migration_tables(bind, include_backup=_has_table(bind, _MYSQL_BACKUP_TABLE))


def _lock_sqlite_migration_table(bind) -> None:
    # Start writer transaction before validation so concurrent inserts wait.
    bind.execute(text(f"UPDATE {_TABLE} SET id = id WHERE 1 = 0"))


def upgrade() -> None:
    bind = op.get_bind()
    if not _has_column(bind, "event_id"):
        if _looks_like_target_schema(bind):
            mysql_locked = False
            if bind.dialect.name == "mysql":
                _lock_mysql_migration_tables(
                    bind, include_backup=_has_table(bind, _MYSQL_BACKUP_TABLE)
                )
                mysql_locked = True
            elif bind.dialect.name == "sqlite":
                _lock_sqlite_migration_table(bind)
            try:
                _create_migration_guards(bind)
                _relock_mysql_migration_tables(bind)
                _repair_target_schema(bind)
                _assert_target_schema_complete(bind)
                if bind.dialect.name == "mysql":
                    _lock_mysql_migration_tables(
                        bind, include_backup=_has_table(bind, _MYSQL_BACKUP_TABLE)
                    )
                if _has_table(bind, _MYSQL_BACKUP_TABLE):
                    op.drop_table(_MYSQL_BACKUP_TABLE)
                    _relock_mysql_migration_tables(bind)
                _drop_migration_guards()
            except Exception:
                _drop_migration_guards()
                raise
            finally:
                if mysql_locked:
                    bind.execute(text("UNLOCK TABLES"))
            return
        if _has_table(bind, _MYSQL_BACKUP_TABLE):
            mysql_locked = False
            try:
                if bind.dialect.name == "mysql":
                    _lock_mysql_migration_tables(bind)
                    mysql_locked = True
                _restore_legacy_schema_objects(bind)
            finally:
                if mysql_locked:
                    bind.execute(text("UNLOCK TABLES"))
            raise RuntimeError("Recovered incomplete Sangat attendance migration; rerun migration")
        raise RuntimeError("Sangat attendance migration left incomplete target schema")
    if bind.dialect.name == "mysql" and _has_table(bind, _MYSQL_BACKUP_TABLE):
        _lock_mysql_migration_tables(bind)
        try:
            _restore_legacy_schema_objects(bind)
        finally:
            bind.execute(text("UNLOCK TABLES"))
        raise RuntimeError("Recovered incomplete Sangat attendance migration; rerun migration")
    mysql_locked = False
    backup_created = False

    try:
        if bind.dialect.name == "mysql":
            _create_migration_guards(bind)
            _create_mysql_backup(bind)
            backup_created = True
            _lock_mysql_migration_tables(bind)
            mysql_locked = True
        elif bind.dialect.name == "sqlite":
            _lock_sqlite_migration_table(bind)
            _create_migration_guards(bind)
        if bind.dialect.name == "mysql":
            _populate_mysql_backup(bind)
        _assert_no_centre_day_duplicates(bind)
        _assert_event_scope_is_valid(bind)
        _drop_triggers(_SCOPE_TRIGGERS)
        if bind.dialect.name == "mysql":
            foreign_key = _event_foreign_key(bind)
            if foreign_key:
                op.drop_constraint(foreign_key, _TABLE, type_="foreignkey")
        with op.batch_alter_table(_TABLE) as batch:
            batch.drop_constraint(_OLD_UNIQUE, type_="unique")
            batch.drop_index(_EVENT_INDEX)
            batch.drop_column("event_id")
            batch.create_unique_constraint(_NEW_UNIQUE, ["centre_id", "attendance_date"])

        if bind.dialect.name == "mysql":
            _lock_mysql_migration_tables(bind)
        _create_migration_guards(bind)
        _repair_target_schema(bind)

        _assert_target_schema_complete(bind)
        if bind.dialect.name == "mysql":
            _lock_mysql_migration_tables(bind)
            op.drop_table(_MYSQL_BACKUP_TABLE)
        _drop_migration_guards()
    except Exception:
        if bind.dialect.name == "mysql" and backup_created:
            _lock_mysql_migration_tables(bind, include_backup=True)
            _restore_legacy_schema_objects(bind)
        elif bind.dialect.name in {"sqlite", "mysql"}:
            _drop_migration_guards()
        raise
    finally:
        if mysql_locked:
            bind.execute(text("UNLOCK TABLES"))


def downgrade() -> None:
    bind = op.get_bind()
    if _has_column(bind, "event_id"):
        if _has_legacy_schema(bind):
            _drop_migration_guards()
            return
        _drop_migration_guards()
        raise RuntimeError("Sangat attendance legacy schema is incomplete after downgrade")
    mysql_locked = False
    try:
        if bind.dialect.name == "mysql":
            _lock_mysql_migration_tables(bind, include_backup=False)
            mysql_locked = True
        elif bind.dialect.name == "sqlite":
            _lock_sqlite_migration_table(bind)
        _create_migration_guards(bind)
        _assert_downgrade_has_no_rows(bind)

        with op.batch_alter_table(_TABLE) as batch:
            batch.drop_constraint(_NEW_UNIQUE, type_="unique")
            batch.add_column(sa.Column("event_id", sa.String(36), nullable=False))
            batch.create_index(_EVENT_INDEX, ["event_id"])
            batch.create_foreign_key("fk_sangat_attendance_event", "event", ["event_id"], ["id"])
            batch.create_unique_constraint(_OLD_UNIQUE, ["event_id", "attendance_date"])

        _create_migration_guards(bind)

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
        _drop_migration_guards()
    except Exception:
        _drop_migration_guards()
        raise
    finally:
        if mysql_locked:
            bind.execute(text("UNLOCK TABLES"))
