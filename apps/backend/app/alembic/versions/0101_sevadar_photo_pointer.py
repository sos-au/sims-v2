"""Move profile photo ownership from Sangat to Sevadar."""

from __future__ import annotations

from contextlib import contextmanager
from importlib import import_module

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "0101_sevadar_photo_pointer"
down_revision = "0100_retire_non_sevadar_photos"
branch_labels = None
depends_on = None


def _has_column(connection, table: str, column: str) -> bool:
    return any(item["name"] == column for item in inspect(connection).get_columns(table))


def _has_foreign_key(connection, table: str, name: str) -> bool:
    return any(item.get("name") == name for item in inspect(connection).get_foreign_keys(table))


def _has_index(connection, table: str, name: str) -> bool:
    return any(item.get("name") == name for item in inspect(connection).get_indexes(table))


@contextmanager
def _sqlite_foreign_keys_disabled(connection):
    if connection.dialect.name != "sqlite":
        yield
        return
    enabled = bool(connection.exec_driver_sql("PRAGMA foreign_keys").scalar())
    if not enabled:
        yield
        return
    with op.get_context().autocommit_block():
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        yield
        connection.exec_driver_sql("PRAGMA foreign_keys=ON")


def _restore_sqlite_triggers(connection) -> None:
    if connection.dialect.name != "sqlite":
        return
    _drop_rebuild_triggers(connection)
    import_module(
        "app.alembic.versions.0092_sevadar_operational_placement"
    )._create_sqlite_triggers()
    updated_at = import_module("app.alembic.versions.0049_updated_at_authority")
    for table in ("sangat", "sevadar"):
        op.execute(updated_at._sqlite_null_trigger(table))
        op.execute(updated_at._sqlite_trigger(table, strict=True))


def _restore_mysql_triggers(connection) -> None:
    if connection.dialect.name != "mysql":
        return
    _drop_rebuild_triggers(connection)
    module = import_module("app.alembic.versions.0092_sevadar_operational_placement")
    module._create_mysql_triggers()
    updated_at = import_module("app.alembic.versions.0049_updated_at_authority")
    for table in ("sangat", "sevadar"):
        op.execute(updated_at._mysql_trigger(table, strict=True))


def _drop_rebuild_triggers(connection) -> None:
    if connection.dialect.name not in {"sqlite", "mysql"}:
        return
    quote = '"' if connection.dialect.name == "sqlite" else "`"
    for name in (
        "trg_seva_scope_insert",
        "trg_seva_scope_update",
        "trg_event_seva_scope_update",
        "trg_sangat_seva_scope_update",
        "trg_sevadar_seva_scope_update",
        "trg_seva_area_seva_scope_update",
        "trg_sangat_updated_at",
        "trg_sevadar_updated_at_not_null",
        "trg_sevadar_updated_at",
    ):
        op.execute(f"DROP TRIGGER IF EXISTS {quote}{name}{quote}")


def _add_sevadar_pointer(connection) -> None:
    if _has_column(connection, "sevadar", "photo_file_id"):
        return
    with _sqlite_foreign_keys_disabled(connection):
        with op.batch_alter_table("sevadar") as batch_op:
            batch_op.add_column(sa.Column("photo_file_id", sa.String(length=36), nullable=True))
            batch_op.create_index("ix_sevadar_photo_file_id", ["photo_file_id"])
            batch_op.create_foreign_key("fk_sevadar_photo_file", "file", ["photo_file_id"], ["id"])


def _drop_sangat_pointer(connection) -> None:
    if not _has_column(connection, "sangat", "photo_file_id"):
        return
    has_foreign_key = _has_foreign_key(connection, "sangat", "fk_sangat_photo_file")
    has_index = _has_index(connection, "sangat", "ix_sangat_photo_file_id")
    with _sqlite_foreign_keys_disabled(connection):
        with op.batch_alter_table("sangat", recreate="always") as batch_op:
            if has_foreign_key:
                batch_op.drop_constraint("fk_sangat_photo_file", type_="foreignkey")
            if has_index:
                batch_op.drop_index("ix_sangat_photo_file_id")
            batch_op.drop_column("photo_file_id")


def upgrade() -> None:
    connection = op.get_bind()
    _drop_rebuild_triggers(connection)
    _add_sevadar_pointer(connection)

    owners = connection.execute(
        sa.text(
            "SELECT s.id, s.sangat_id, m.photo_file_id "
            "FROM sevadar s JOIN sangat m ON m.id = s.sangat_id "
            "WHERE m.photo_file_id IS NOT NULL"
        )
    ).all()
    for sevadar_id, sangat_id, file_id in owners:
        connection.execute(
            sa.text("UPDATE sevadar SET photo_file_id = :file_id WHERE id = :sevadar_id"),
            {"file_id": file_id, "sevadar_id": sevadar_id},
        )
        connection.execute(
            sa.text(
                "UPDATE file SET entity_type = 'sevadar', entity_id = :sevadar_id "
                "WHERE entity_type = 'sangat' AND entity_id = :sangat_id "
                "AND document_type LIKE 'profile_photo%'"
            ),
            {"sevadar_id": sevadar_id, "sangat_id": sangat_id},
        )

    _drop_sangat_pointer(connection)
    _restore_sqlite_triggers(connection)
    _restore_mysql_triggers(connection)


def downgrade() -> None:
    connection = op.get_bind()
    _drop_rebuild_triggers(connection)
    if not _has_column(connection, "sangat", "photo_file_id"):
        with _sqlite_foreign_keys_disabled(connection):
            with op.batch_alter_table("sangat") as batch_op:
                batch_op.add_column(sa.Column("photo_file_id", sa.String(length=36), nullable=True))
                batch_op.create_index("ix_sangat_photo_file_id", ["photo_file_id"])
                batch_op.create_foreign_key(
                    "fk_sangat_photo_file", "file", ["photo_file_id"], ["id"]
                )

    owners = connection.execute(
        sa.text(
            "SELECT s.id, s.sangat_id, s.photo_file_id "
            "FROM sevadar s WHERE s.photo_file_id IS NOT NULL"
        )
    ).all()
    for sevadar_id, sangat_id, file_id in owners:
        connection.execute(
            sa.text("UPDATE sangat SET photo_file_id = :file_id WHERE id = :sangat_id"),
            {"file_id": file_id, "sangat_id": sangat_id},
        )
        connection.execute(
            sa.text(
                "UPDATE file SET entity_type = 'sangat', entity_id = :sangat_id "
                "WHERE entity_type = 'sevadar' AND entity_id = :sevadar_id "
                "AND document_type LIKE 'profile_photo%'"
            ),
            {"sangat_id": sangat_id, "sevadar_id": sevadar_id},
        )

    has_foreign_key = _has_foreign_key(connection, "sevadar", "fk_sevadar_photo_file")
    has_index = _has_index(connection, "sevadar", "ix_sevadar_photo_file_id")
    with _sqlite_foreign_keys_disabled(connection):
        with op.batch_alter_table("sevadar", recreate="always") as batch_op:
            if has_foreign_key:
                batch_op.drop_constraint("fk_sevadar_photo_file", type_="foreignkey")
            if has_index:
                batch_op.drop_index("ix_sevadar_photo_file_id")
            batch_op.drop_column("photo_file_id")
    _restore_sqlite_triggers(connection)
    _restore_mysql_triggers(connection)
