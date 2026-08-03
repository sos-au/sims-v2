"""Rename member domain to sangat.

Revision ID: 0045_sangat_domain_rename
Revises: 0044_sangat_attendance_integrity
"""

from __future__ import annotations

import hashlib
import json
import uuid

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text

revision = "0045_sangat_domain_rename"
down_revision = "0044_sangat_attendance_integrity"
branch_labels = None
depends_on = None


TABLE_RENAMES = (
    ("member", "sangat"),
    ("member_address", "sangat_address"),
    ("family_member", "family_sangat"),
)

COLUMN_RENAMES = (
    ("sangat_address", "member_id", "sangat_id"),
    ("family_sangat", "member_id", "sangat_id"),
    ("sevadar", "member_id", "sangat_id"),
    ("waitlist_entry", "member_id", "sangat_id"),
    ("rotation_proposal", "member_id", "sangat_id"),
    ("rotation_lead_feedback", "member_id", "sangat_id"),
)

CHILD_TABLES = (
    "sevadar",
    "waitlist_entry",
    "rotation_proposal",
    "rotation_lead_feedback",
)

PERMISSION_RENAMES = (
    ("member.read", "sangat.read", "View sangat people", "View sangat members"),
    ("member.write", "sangat.write", "Create and edit sangat people", "Create and edit members"),
    ("member.delete", "sangat.delete", "Delete sangat people", "Delete members"),
)

INDEX_RENAMES = (
    ("sangat", "ix_member_centre_id", "ix_sangat_centre_id", ("centre_id",)),
    (
        "sangat_address",
        "ix_member_address_member_id",
        "ix_sangat_address_sangat_id",
        ("sangat_id",),
    ),
    ("sangat", "ix_member_photo_file_id", "ix_sangat_photo_file_id", ("photo_file_id",)),
    (
        "family_sangat",
        "ix_family_member_family_id",
        "ix_family_sangat_family_id",
        ("family_id",),
    ),
    (
        "family_sangat",
        "ix_family_member_member_id",
        "ix_family_sangat_sangat_id",
        ("sangat_id",),
    ),
    ("sevadar", "ix_sevadar_member_id", "ix_sevadar_sangat_id", ("sangat_id",)),
    (
        "waitlist_entry",
        "ix_waitlist_entry_member_id",
        "ix_waitlist_entry_sangat_id",
        ("sangat_id",),
    ),
    (
        "rotation_proposal",
        "ix_rotation_proposal_member_id",
        "ix_rotation_proposal_sangat_id",
        ("sangat_id",),
    ),
    (
        "rotation_lead_feedback",
        "ix_rotation_lead_feedback_member_id",
        "ix_rotation_lead_feedback_sangat_id",
        ("sangat_id",),
    ),
)


def _set_sqlite_foreign_keys(enabled: bool) -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        bind.exec_driver_sql(f"PRAGMA foreign_keys={'ON' if enabled else 'OFF'}")


def _rename_column(table: str, old: str, new: str) -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table(table, recreate="always") as batch_op:
            batch_op.alter_column(old, new_column_name=new)
        return
    if bind.dialect.name == "mysql":
        op.execute(f"ALTER TABLE `{table}` RENAME COLUMN `{old}` TO `{new}`")
        return
    raise RuntimeError(f"Sangat domain rename is not implemented for {bind.dialect.name}")


def _rename_indexes(reverse: bool = False) -> None:
    bind = op.get_bind()
    for table, old, new, columns in INDEX_RENAMES:
        source, target = (new, old) if reverse else (old, new)
        actual_table = "member" if reverse and table == "sangat" else table
        if reverse:
            index_columns = tuple(
                "member_id" if column == "sangat_id" else column for column in columns
            )
        else:
            index_columns = columns
        if bind.dialect.name == "mysql":
            op.execute(f"ALTER TABLE `{actual_table}` RENAME INDEX `{source}` TO `{target}`")
        elif bind.dialect.name == "sqlite":
            op.drop_index(source, table_name=actual_table)
            op.create_index(target, actual_table, list(index_columns))
        else:
            raise RuntimeError(f"Sangat domain rename is not implemented for {bind.dialect.name}")


def _rename_tables(reverse: bool = False, include_primary: bool = True) -> None:
    table_renames = TABLE_RENAMES if include_primary else TABLE_RENAMES[1:]
    for old, new in reversed(table_renames) if reverse else table_renames:
        op.rename_table(new if reverse else old, old if reverse else new)


def _repoint_sqlite_foreign_keys(source: str, target: str) -> None:
    bind = op.get_bind()
    if bind.dialect.name != "sqlite":
        return

    for table_name, _, _ in COLUMN_RENAMES:
        metadata = sa.MetaData()
        table = sa.Table(table_name, metadata, autoload_with=bind, resolve_fks=False)
        member_constraints = [
            constraint
            for constraint in table.constraints
            if isinstance(constraint, sa.ForeignKeyConstraint)
            and any(
                element.target_fullname.startswith(f"{source}.") for element in constraint.elements
            )
        ]
        if not member_constraints:
            continue
        for constraint in member_constraints:
            table.constraints.remove(constraint)
            table.append_constraint(
                sa.ForeignKeyConstraint(
                    [element.parent.name for element in constraint.elements],
                    [
                        element.target_fullname.replace(f"{source}.", f"{target}.", 1)
                        for element in constraint.elements
                    ],
                    name=constraint.name,
                    ondelete=constraint.ondelete,
                    onupdate=constraint.onupdate,
                )
            )
        with op.batch_alter_table(table_name, recreate="always", copy_from=table):
            pass


def _rename_columns(reverse: bool = False) -> None:
    for table, old, new in COLUMN_RENAMES:
        actual_table = table
        if not reverse:
            actual_table = next(
                (old_table for old_table, new_table in TABLE_RENAMES if new_table == table),
                table,
            )
        _rename_column(actual_table, new if reverse else old, old if reverse else new)


def _rename_persisted_entity_types(reverse: bool = False) -> None:
    source, target = ("sangat", "member") if reverse else ("member", "sangat")
    bind = op.get_bind()
    for table in ("audit_log", "external_identifier_alias", "file"):
        bind.execute(
            text(f"UPDATE {table} SET entity_type = :target WHERE entity_type = :source"),
            {"source": source, "target": target},
        )
    bind.execute(
        text("UPDATE identifier_namespace SET entity_type = :target WHERE entity_type = :source"),
        {"source": source, "target": target},
    )


def _active_key(
    source_system: str,
    namespace: str,
    entity_type: str,
    external_id: str,
    site_scope: str | None,
) -> str:
    payload = json.dumps(
        [source_system, namespace, entity_type, external_id, site_scope],
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode()
    return hashlib.sha256(payload).hexdigest()


def _recompute_active_keys(reverse: bool = False) -> None:
    source, target = ("sangat", "member") if reverse else ("member", "sangat")
    bind = op.get_bind()
    rows = bind.execute(
        text(
            "SELECT id, source_system, namespace, external_id, site_scope "
            "FROM external_identifier_alias WHERE entity_type = :source "
            "AND active_key IS NOT NULL"
        ),
        {"source": source},
    ).mappings()
    for row in rows:
        bind.execute(
            text("UPDATE external_identifier_alias SET active_key = :active_key WHERE id = :id"),
            {
                "id": row["id"],
                "active_key": _active_key(
                    row["source_system"],
                    row["namespace"],
                    target,
                    row["external_id"],
                    row["site_scope"],
                ),
            },
        )


def _rename_permissions(reverse: bool = False) -> None:
    bind = op.get_bind()
    for member_code, sangat_code, description, legacy_description in PERMISSION_RENAMES:
        source_code, target_code = (
            (sangat_code, member_code) if reverse else (member_code, sangat_code)
        )
        source = (
            bind.execute(text("SELECT * FROM permission WHERE code = :code"), {"code": source_code})
            .mappings()
            .first()
        )
        if source is None:
            continue
        target = bind.execute(
            text("SELECT id FROM permission WHERE code = :code"), {"code": target_code}
        ).scalar_one_or_none()
        if target is None:
            target = str(uuid.uuid5(uuid.NAMESPACE_URL, f"sims:permission:{target_code}"))
        if source["id"] == target:
            bind.execute(
                text(
                    "UPDATE permission SET code = :code, module = :module, "
                    "description = :description WHERE id = :id"
                ),
                {
                    "id": source["id"],
                    "code": target_code,
                    "module": target_code.split(".", 1)[0],
                    "description": description if not reverse else legacy_description,
                },
            )
            continue
        target_exists = bind.execute(
            text("SELECT 1 FROM permission WHERE id = :id"), {"id": target}
        ).scalar_one_or_none()
        if target_exists is None:
            target_module = target_code.split(".", 1)[0]
            target_description = description if not reverse else legacy_description
            bind.execute(
                text(
                    "INSERT INTO permission "
                    "(id, code, module, description, created_by, created_at, "
                    "updated_by, updated_at) "
                    "VALUES (:id, :code, :module, :description, :created_by, :created_at, "
                    ":updated_by, :updated_at)"
                ),
                {
                    "id": target,
                    "code": target_code,
                    "module": target_module,
                    "description": target_description,
                    "created_by": source["created_by"],
                    "created_at": source["created_at"],
                    "updated_by": source["updated_by"],
                    "updated_at": source["updated_at"],
                },
            )
        duplicate_role_ids = (
            bind.execute(
                text("SELECT role_id FROM role_permission WHERE permission_id = :target_id"),
                {"target_id": target},
            )
            .scalars()
            .all()
        )
        for role_id in duplicate_role_ids:
            bind.execute(
                text(
                    "DELETE FROM role_permission WHERE role_id = :role_id "
                    "AND permission_id = :source_id"
                ),
                {"role_id": role_id, "source_id": source["id"]},
            )
        bind.execute(
            text(
                "UPDATE role_permission SET permission_id = :target_id "
                "WHERE permission_id = :source_id"
            ),
            {"source_id": source["id"], "target_id": target},
        )
        bind.execute(text("DELETE FROM permission WHERE id = :id"), {"id": source["id"]})


def _rename_named_constraints(reverse: bool = False) -> None:
    bind = op.get_bind()
    if bind.dialect.name != "mysql":
        return
    unique_names = (
        ("family_sangat", "uq_family_member_member", "uq_family_sangat_sangat"),
        ("sevadar", "uq_sevadar_member_id", "uq_sevadar_sangat_id"),
    )
    for table, old, new in unique_names:
        source, target = (new, old) if reverse else (old, new)
        op.execute(f"ALTER TABLE `{table}` RENAME INDEX `{source}` TO `{target}`")
    old_fk, new_fk = (
        ("fk_sangat_photo_file", "fk_member_photo_file")
        if reverse
        else ("fk_member_photo_file", "fk_sangat_photo_file")
    )
    table = "member" if reverse else "sangat"
    op.execute(f"ALTER TABLE `{table}` DROP FOREIGN KEY `{old_fk}`")
    op.execute(
        f"ALTER TABLE `{table}` ADD CONSTRAINT `{new_fk}` FOREIGN KEY (`photo_file_id`) "
        "REFERENCES `file` (`id`) ON DELETE SET NULL"
    )


def _drop_updated_at_triggers(table_names: tuple[str, ...]) -> None:
    bind = op.get_bind()
    for table in table_names:
        trigger = f"trg_{table}_updated_at"
        if bind.dialect.name == "sqlite":
            op.execute(f'DROP TRIGGER IF EXISTS "{trigger}"')
        elif bind.dialect.name == "mysql":
            op.execute(f"DROP TRIGGER IF EXISTS `{trigger}`")
        else:
            raise RuntimeError(f"Sangat domain rename is not implemented for {bind.dialect.name}")


def _restore_updated_at_triggers(reverse: bool = False) -> None:
    bind = op.get_bind()
    renamed_tables = tuple(old if reverse else new for old, new in TABLE_RENAMES)
    table_names = renamed_tables + CHILD_TABLES
    for table in table_names:
        trigger = f"trg_{table}_updated_at"
        if bind.dialect.name == "sqlite":
            op.execute(
                f'CREATE TRIGGER IF NOT EXISTS "{trigger}" AFTER UPDATE ON "{table}" '
                'FOR EACH ROW WHEN NEW."updated_at" = OLD."updated_at" BEGIN '
                f"UPDATE \"{table}\" SET \"updated_at\" = STRFTIME('%Y-%m-%d %H:%M:%f', 'now') "
                'WHERE "id" = NEW."id"; END'
            )
        elif bind.dialect.name == "mysql":
            op.execute(f"DROP TRIGGER IF EXISTS `{trigger}`")
            op.execute(
                f"CREATE TRIGGER `{trigger}` BEFORE UPDATE ON `{table}` FOR EACH ROW BEGIN "
                "IF NEW.`updated_at` = OLD.`updated_at` THEN "
                "SET NEW.`updated_at` = UTC_TIMESTAMP(6); END IF; END"
            )
        else:
            raise RuntimeError(f"Sangat domain rename is not implemented for {bind.dialect.name}")


def upgrade() -> None:
    _drop_updated_at_triggers(tuple(old for old, _ in TABLE_RENAMES) + CHILD_TABLES)
    _set_sqlite_foreign_keys(False)
    _recompute_active_keys()
    _rename_persisted_entity_types()
    _rename_permissions()
    _rename_columns()
    _rename_tables()
    _repoint_sqlite_foreign_keys("member", "sangat")
    _rename_indexes()
    _rename_named_constraints()
    _restore_updated_at_triggers()


def downgrade() -> None:
    _drop_updated_at_triggers(tuple(new for _, new in TABLE_RENAMES) + CHILD_TABLES)
    _set_sqlite_foreign_keys(False)
    op.rename_table("sangat", "member")
    _repoint_sqlite_foreign_keys("sangat", "member")
    _rename_columns(reverse=True)
    _rename_indexes(reverse=True)
    _rename_named_constraints(reverse=True)
    _rename_tables(reverse=True, include_primary=False)
    _recompute_active_keys(reverse=True)
    _rename_persisted_entity_types(reverse=True)
    _rename_permissions(reverse=True)
    _restore_updated_at_triggers(reverse=True)
