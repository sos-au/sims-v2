"""Repair triggers needed by the person deletion mutation window."""

from importlib import import_module

from alembic import op


revision = "0119_person_delete_triggers"
down_revision = "0118_person_deletion"
branch_labels = None
depends_on = None


def _refresh_triggers() -> None:
    connection = op.get_bind()
    trigger_module = import_module("app.alembic.versions.0101_sevadar_photo_pointer")
    if connection.dialect.name == "sqlite":
        trigger_module._restore_sqlite_triggers(connection)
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
