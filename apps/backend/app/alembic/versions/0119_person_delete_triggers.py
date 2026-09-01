"""Repair triggers needed by the person deletion mutation window."""

from importlib import import_module

from alembic import op
from sqlalchemy import text

revision = "0119_person_delete_triggers"
down_revision = "0118_person_deletion"
branch_labels = None
depends_on = None


def _restore_check_in_timestamp_trigger(connection) -> None:
    updated_at = import_module("app.alembic.versions.0049_updated_at_authority")
    for trigger_name in (
        "trg_check_in_rule_updated_at",
        "trg_check_in_rule_updated_at_not_null",
    ):
        connection.execute(text(f'DROP TRIGGER IF EXISTS "{trigger_name}"'))
    connection.execute(text(updated_at._sqlite_null_trigger("check_in_rule")))
    connection.execute(text(updated_at._sqlite_trigger("check_in_rule", strict=False)))


def _refresh_triggers() -> None:
    connection = op.get_bind()
    trigger_module = import_module("app.alembic.versions.0101_sevadar_photo_pointer")
    if connection.dialect.name == "sqlite":
        trigger_module._restore_sqlite_triggers(connection)
        _restore_check_in_timestamp_trigger(connection)
        audit_module = import_module("app.services.audit_append_only")
        audit_module.drop_append_only_triggers(connection)
        audit_module.create_append_only_triggers(connection)
        for trigger_name in audit_module.UPDATED_AT_TRIGGERS:
            connection.execute(text(f'DROP TRIGGER IF EXISTS "{trigger_name}"'))
        return
    if connection.dialect.name != "mysql":
        return

    trigger_module._restore_mysql_triggers(connection)
    audit_module = import_module("app.services.audit_append_only")
    event_module = import_module("app.alembic.versions.0072_domain_integrity")
    audit_module.drop_append_only_triggers(connection)
    audit_module.create_append_only_triggers(connection)
    event_module._drop_event_append_only_triggers()
    event_module._create_event_append_only_triggers()


def upgrade() -> None:
    _refresh_triggers()


def downgrade() -> None:
    # Keep the flag-aware definitions when rolling back this metadata-only step.
    _refresh_triggers()
