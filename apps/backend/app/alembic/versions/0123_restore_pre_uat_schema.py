"""Restore the pre-UAT schema for the rolled-back application code."""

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


def _migration(revision_id: str):
    return import_module(f"app.alembic.versions.{revision_id}")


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
        bind.execute(
            sa.text(
                "UPDATE seva SET role = CASE role "
                "WHEN 'SEVADAR' THEN 'SEVADAR' WHEN 'COORDINATOR' THEN 'COORDINATOR' "
                "WHEN 'ASSISTANT_COORDINATOR' THEN 'ASSISTANT_COORDINATOR' "
                "WHEN 'LEAD' THEN 'LEAD' ELSE 'SEVADAR' END"
            )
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
    for revision_id in _REVERTED_REVISIONS:
        if revision_id == "0115_domain_contracts":
            _restore_legacy_domain_values(bind)
        _migration(revision_id).downgrade()
    _restore_runtime_triggers(bind)


def downgrade() -> None:
    """Restore the published schema when this compatibility step is removed."""
    for revision_id in reversed(_REVERTED_REVISIONS):
        _migration(revision_id).upgrade()
