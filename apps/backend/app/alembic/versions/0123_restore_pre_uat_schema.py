"""Restore the pre-UAT schema for the rolled-back application code."""

from datetime import UTC, datetime
from importlib import import_module

import sqlalchemy as sa
from alembic import op

revision = "0123_restore_pre_uat_schema"
down_revision = "0122_merge_rotation_and_canonical_heads"
branch_labels = None
depends_on = None

_REVERTED_REVISIONS = (
    "0121_canonical_reference_codes",
    "0120_sevadar_attendance_corrections",
    "0119_person_delete_triggers",
    "0118_person_deletion",
    "0117_duplicate_review",
    "0116_centre_catalogue_scope",
    "0115_domain_contracts",
    "0115_rotation_cycle_open_uniqueness",
)

_LEGACY_SEVA_ROLES = {
    "SEVADAR": "SEVADAR",
    "COORDINATOR": "COORDINATOR",
    "ASSISTANT_COORDINATOR": "ASSISTANT_COORDINATOR",
    "LEAD": "LEAD",
    "HEAD_SEVADAR": "LEAD",
    "SECOND_INCHARGE": "ASSISTANT_COORDINATOR",
    "RELIEF_SEVADAR": "SEVADAR",
    "ASSISTANT_SECRETARY": "ASSISTANT_COORDINATOR",
    "TREASURER": "COORDINATOR",
    "CONVENOR": "LEAD",
    "SECRETARY": "ASSISTANT_COORDINATOR",
    "NATIONAL_TREASURER": "COORDINATOR",
    "CHAIRMAN": "LEAD",
    "REPRESENTATIVE": "COORDINATOR",
    "THIRD_INCHARGE": "ASSISTANT_COORDINATOR",
}


def _validate_rollback_preconditions(bind) -> None:
    duplicate = bind.execute(
        sa.text(
            "SELECT centre_id, category_area_id, cycle_year, COUNT(*) AS row_count "
            "FROM rotation_cycle GROUP BY centre_id, category_area_id, cycle_year "
            "HAVING COUNT(*) > 1 LIMIT 1"
        )
    ).first()
    if duplicate is not None:
        raise RuntimeError(
            "0123 cannot restore legacy rotation uniqueness with duplicate cycles: "
            f"centre_id={duplicate.centre_id} "
            f"category_area_id={duplicate.category_area_id} "
            f"cycle_year={duplicate.cycle_year} count={duplicate.row_count}"
        )
    unsupported_roles = {
        str(row[0])
        for row in bind.execute(sa.text("SELECT DISTINCT role FROM seva")).all()
        if str(row[0]) not in _LEGACY_SEVA_ROLES
    }
    if unsupported_roles:
        raise RuntimeError(
            "0123 cannot restore unmappable Seva roles: " + ", ".join(sorted(unsupported_roles))
        )


def _migration(revision_id: str):
    return import_module(f"app.alembic.versions.{revision_id}")


def _unique_legacy_code(value: str, fallback: str, max_length: int, used: set[str]) -> str:
    base = (value or fallback)[:max_length] or fallback[:max_length] or "ITEM"
    candidate = base
    suffix_number = 2
    while candidate.casefold() in used:
        suffix = f"_{suffix_number}"
        candidate = f"{base[: max_length - len(suffix)]}{suffix}"
        suffix_number += 1
    used.add(candidate.casefold())
    return candidate


def _restore_legacy_reference_codes(bind) -> None:
    event_type_rows = bind.execute(sa.text("SELECT id, code FROM event_type ORDER BY id")).all()
    event_type_codes: dict[str, str] = {}
    used_event_type_codes: set[str] = set()
    for event_type_id, code in event_type_rows:
        restored = {"regular_seva": "REGS", "master_tour": "MASTR"}.get(str(code), str(code))
        event_type_codes[str(event_type_id)] = _unique_legacy_code(
            restored,
            f"EVENT_{event_type_id}",
            20,
            used_event_type_codes,
        )
    for event_type_id, _ in event_type_rows:
        bind.execute(
            sa.text("UPDATE event_type SET code = :code WHERE id = :id"),
            {"code": f"__rollback_event_type_{event_type_id}", "id": event_type_id},
        )
    for event_type_id, code in event_type_codes.items():
        bind.execute(
            sa.text("UPDATE event_type SET code = :code WHERE id = :id"),
            {"code": code, "id": event_type_id},
        )

    rows = bind.execute(
        sa.text(
            "SELECT seva_area.id, seva_area.code, event_type.code "
            "FROM seva_area JOIN event_type ON event_type.id = seva_area.event_type_id "
            "ORDER BY seva_area.id"
        )
    ).all()
    used_area_codes: set[str] = set()
    restored_codes: list[tuple[str, str]] = []
    for area_id, code, event_type_code in rows:
        prefix = str(event_type_code)
        value = str(code)
        for canonical_prefix in ("regular_seva", "master_tour"):
            if value.startswith(f"{canonical_prefix}."):
                value = f"{prefix}.{value.removeprefix(f'{canonical_prefix}.')}"
                break
        restored_codes.append(
            (
                str(area_id),
                _unique_legacy_code(value, f"AREA_{area_id}", 30, used_area_codes),
            )
        )

    for area_id, _ in restored_codes:
        bind.execute(
            sa.text("UPDATE seva_area SET code = :code WHERE id = :id"),
            {"code": f"__rollback_seva_area_{area_id}", "id": area_id},
        )
    for area_id, code in restored_codes:
        bind.execute(
            sa.text("UPDATE seva_area SET code = :code WHERE id = :id"),
            {"code": code, "id": area_id},
        )


def _relax_mysql_domain_types(bind) -> None:
    if bind.dialect.name != "mysql":
        return
    columns = (
        ("sangat", "gender", "NULL"),
        ("sangat", "title", "NULL"),
        ("sangat", "status", "NOT NULL DEFAULT 'ACTIVE'"),
        ("sevadar", "status", "NOT NULL DEFAULT 'PENDING'"),
        ("seva", "role", "NOT NULL DEFAULT 'SEVADAR'"),
    )
    for table, column, definition in columns:
        bind.exec_driver_sql(
            f"ALTER TABLE `{table}` MODIFY COLUMN `{column}` VARCHAR(32) {definition}"
        )


def _remove_rolled_back_permissions(bind) -> None:
    codes = ("event_type.manage", "person.delete")
    permission_ids = {
        str(row[0]): str(row[1])
        for row in bind.execute(
            sa.text("SELECT code, id FROM permission WHERE code IN (:event_type, :person)"),
            {"event_type": codes[0], "person": codes[1]},
        ).all()
    }
    for permission_id in permission_ids.values():
        bind.execute(
            sa.text("DELETE FROM role_permission WHERE permission_id = :permission_id"),
            {"permission_id": permission_id},
        )
        bind.execute(
            sa.text("DELETE FROM permission WHERE id = :permission_id"),
            {"permission_id": permission_id},
        )


def _restore_published_permissions(bind) -> None:
    from app.models.role_enum import Role, permission_id, role_id

    permissions = (
        ("event_type.manage", "event_type", "Create, edit and deactivate event types"),
        ("person.delete", "person", "Permanently delete a person"),
        ("attendance.delete", "attendance", "Delete attendance records"),
    )
    now = datetime.now(UTC).replace(tzinfo=None)
    existing = {
        str(row[0])
        for row in bind.execute(
            sa.text(
                "SELECT code FROM permission WHERE code IN (:event_type, :person, :attendance)"
            ),
            {
                "event_type": permissions[0][0],
                "person": permissions[1][0],
                "attendance": permissions[2][0],
            },
        ).all()
    }
    for code, module, description in permissions:
        if code not in existing:
            bind.execute(
                sa.text(
                    "INSERT INTO permission "
                    "(id, code, module, description, created_by, created_at, "
                    "updated_by, updated_at) "
                    "VALUES (:id, :code, :module, :description, NULL, :now, NULL, :now)"
                ),
                {
                    "id": permission_id(code),
                    "code": code,
                    "module": module,
                    "description": description,
                    "now": now,
                },
            )
    links = (
        (Role.NATIONAL_ADMIN, "event_type.manage"),
        (Role.NATIONAL_ADMIN, "person.delete"),
        (Role.NATIONAL_ADMIN, "attendance.delete"),
        (Role.CENTRE_ADMIN, "person.delete"),
        (Role.CENTRE_ADMIN, "attendance.delete"),
        (Role.CENTRE_ADMIN, "seva_area.manage"),
    )
    for role, code in links:
        bind.execute(
            sa.text(
                "INSERT INTO role_permission (role_id, permission_id) "
                "SELECT :role_id, :permission_id "
                "WHERE NOT EXISTS ("
                "SELECT 1 FROM role_permission "
                "WHERE role_id = :role_id AND permission_id = :permission_id)"
            ),
            {"role_id": role_id(role), "permission_id": permission_id(code)},
        )


def _restore_legacy_domain_values(bind) -> None:
    check_constraints_enabled = True
    if bind.dialect.name == "sqlite":
        check_constraints_enabled = bool(
            bind.exec_driver_sql("PRAGMA ignore_check_constraints").scalar()
        )
        bind.exec_driver_sql("PRAGMA ignore_check_constraints = 1")
    try:
        bind.execute(
            sa.text(
                "UPDATE sangat SET "
                "gender = CASE gender WHEN 'MALE' THEN 'M' WHEN 'FEMALE' THEN 'F' ELSE gender END, "
                "title = CASE title WHEN 'MR' THEN 'Mr' WHEN 'MRS' THEN 'Mrs' "
                "WHEN 'MS' THEN 'Ms' WHEN 'OTHER' THEN 'Other' ELSE title END, "
                "status = CASE status WHEN 'MOVED_INTERSTATE' THEN 'MOVED' "
                "WHEN 'LEFT_COUNTRY' THEN 'INACTIVE' WHEN 'OPTOUT' THEN 'INACTIVE' "
                "WHEN 'UNREACHABLE_BY_PHONE' THEN 'INACTIVE' ELSE status END"
            )
        )
        bind.execute(
            sa.text(
                "UPDATE sevadar SET status = CASE status "
                "WHEN 'Active' THEN 'ACTIVE' WHEN 'Cancelled' THEN 'INACTIVE' "
                "WHEN 'On Break' THEN 'PENDING' WHEN 'Pipeline' THEN 'PENDING' "
                "WHEN 'Closed' THEN 'INACTIVE' WHEN 'Blocked' THEN 'BLOCKED' "
                "ELSE status END"
            )
        )
        role_rows = bind.execute(sa.text("SELECT id, role FROM seva")).all()
        for seva_id, role in role_rows:
            restored = _LEGACY_SEVA_ROLES.get(str(role))
            if restored is None:
                raise RuntimeError(f"0123 cannot restore unknown Seva role {role!r}")
            if restored != role:
                bind.execute(
                    sa.text("UPDATE seva SET role = :role WHERE id = :id"),
                    {"role": restored, "id": seva_id},
                )
    finally:
        if bind.dialect.name == "sqlite":
            bind.exec_driver_sql(
                f"PRAGMA ignore_check_constraints = {1 if check_constraints_enabled else 0}"
            )


def _restore_runtime_triggers(bind) -> None:
    placement = _migration("0092_sevadar_operational_placement")
    placement._drop_triggers(bind)
    if bind.dialect.name == "sqlite":
        placement._create_sqlite_triggers()
    else:
        placement._create_mysql_triggers()

    updated_at = _migration("0049_updated_at_authority")
    updated_at._apply(strict=True)
    if bind.dialect.name == "sqlite":
        quote = '"'
        now_expression = "STRFTIME('%Y-%m-%d %H:%M:%f', 'now')"
        for table in ("check_in_rule",):
            trigger = updated_at._trigger_name(table)
            quoted_table = f"{quote}{table}{quote}"
            quoted_trigger = f"{quote}{trigger}{quote}"
            bind.execute(sa.text(f"DROP TRIGGER IF EXISTS {quoted_trigger}"))
            bind.execute(
                sa.text(
                    f"CREATE TRIGGER {quoted_trigger} AFTER UPDATE ON {quoted_table} "
                    f"FOR EACH ROW WHEN NEW.{quote}updated_at{quote} IS NOT {now_expression} "
                    f"BEGIN UPDATE {quoted_table} SET {quote}updated_at{quote} = "
                    f"{now_expression} WHERE {quote}id{quote} = NEW.{quote}id{quote}; END"
                )
            )
    quote = "`" if bind.dialect.name == "mysql" else '"'
    for trigger_name in (
        "trg_audit_log_updated_at",
        "trg_audit_log_updated_at_not_null",
    ):
        bind.execute(sa.text(f"DROP TRIGGER IF EXISTS {quote}{trigger_name}{quote}"))


def upgrade() -> None:
    """Project the published schema back to the rolled-back application contract."""
    bind = op.get_bind()
    _validate_rollback_preconditions(bind)
    _restore_legacy_reference_codes(bind)
    for revision_id in _REVERTED_REVISIONS:
        if revision_id == "0115_domain_contracts":
            _relax_mysql_domain_types(bind)
            _restore_legacy_domain_values(bind)
        _migration(revision_id).downgrade()
    _remove_rolled_back_permissions(bind)
    _restore_runtime_triggers(bind)


def downgrade() -> None:
    """Reject reversal when scoped data makes the projection irreversible."""
    bind = op.get_bind()
    area_count = bind.execute(sa.text("SELECT COUNT(*) FROM seva_area")).scalar_one()
    if area_count:
        raise RuntimeError(
            "0123 cannot downgrade a populated seva_area table after scope projection"
        )
    for revision_id in reversed(_REVERTED_REVISIONS):
        _migration(revision_id).upgrade()
    _restore_published_permissions(bind)
