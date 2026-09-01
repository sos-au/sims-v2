"""Add staged permanent person deletion state and remove person soft delete."""

from importlib import import_module

import sqlalchemy as sa
from alembic import op

revision = "0118_person_deletion"
down_revision = "0117_duplicate_review"
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()
    trigger_module = import_module("app.alembic.versions.0101_sevadar_photo_pointer")
    audit_module = import_module("app.services.audit_append_only")
    event_module = import_module("app.alembic.versions.0072_domain_integrity")
    trigger_module._drop_rebuild_triggers(connection)
    op.create_table(
        "person_deletion_operation",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("status", sa.String(length=40), nullable=False),
        sa.Column("deletion_type", sa.String(length=16), nullable=False),
        sa.Column("centre_id", sa.String(length=36), sa.ForeignKey("centre.id"), nullable=True),
        sa.Column("actor_id", sa.String(length=36), nullable=True),
        sa.Column("reason_code", sa.String(length=64), nullable=True),
        sa.Column("grouped_counts", sa.JSON(), nullable=False),
        sa.Column("staged_keys", sa.JSON(), nullable=False),
        sa.Column("last_error", sa.String(length=500), nullable=True),
        sa.Column("committed_at", sa.DateTime(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_person_deletion_operation_status", "person_deletion_operation", ["status"])
    with trigger_module._sqlite_foreign_keys_disabled(connection):
        with op.batch_alter_table("sangat") as batch_op:
            batch_op.drop_column("deleted_at")
        with op.batch_alter_table("sevadar") as batch_op:
            batch_op.drop_column("deleted_at")
    if connection.dialect.name == "sqlite":
        trigger_module._restore_sqlite_triggers(connection)
    elif connection.dialect.name == "mysql":
        trigger_module._restore_mysql_triggers(connection)
        audit_module.drop_append_only_triggers(connection)
        audit_module.create_append_only_triggers(connection)
        event_module._drop_event_append_only_triggers()
        event_module._create_event_append_only_triggers()
    op.create_index(
        "ix_person_deletion_operation_centre_id", "person_deletion_operation", ["centre_id"]
    )

    bind = op.get_bind()
    from app.services.auth import seed_permissions

    seed_permissions(bind, {"person.delete"})


def downgrade() -> None:
    connection = op.get_bind()
    trigger_module = import_module("app.alembic.versions.0101_sevadar_photo_pointer")
    trigger_module._drop_rebuild_triggers(connection)
    op.drop_index("ix_person_deletion_operation_centre_id", table_name="person_deletion_operation")
    op.drop_index("ix_person_deletion_operation_status", table_name="person_deletion_operation")
    op.drop_table("person_deletion_operation")
    with trigger_module._sqlite_foreign_keys_disabled(connection):
        with op.batch_alter_table("sangat") as batch_op:
            batch_op.add_column(sa.Column("deleted_at", sa.DateTime(), nullable=True))
        with op.batch_alter_table("sevadar") as batch_op:
            batch_op.add_column(sa.Column("deleted_at", sa.DateTime(), nullable=True))
    trigger_module._restore_sqlite_triggers(connection)
    trigger_module._restore_mysql_triggers(connection)
