"""Add staged permanent person deletion state and remove person soft delete."""

from importlib import import_module

import sqlalchemy as sa
from alembic import op

revision = "0118_person_deletion"
down_revision = "0117_duplicate_review"
branch_labels = None
depends_on = None


def _purge_legacy_soft_deleted_people(connection) -> None:
    """Remove pre-deletion soft-deleted people before their marker is removed."""
    table_names = set(sa.inspect(connection).get_table_names())

    def delete_rows(table: str, column: str, values: list[str]) -> None:
        if not values or table not in table_names:
            return
        columns = {column_info["name"] for column_info in sa.inspect(connection).get_columns(table)}
        if column not in columns:
            return
        marks = ",".join(f":value_{index}" for index in range(len(values)))
        connection.execute(
            sa.text(f"DELETE FROM {table} WHERE {column} IN ({marks})"),
            {f"value_{index}": value for index, value in enumerate(values)},
        )

    def select_ids(query: str, params: dict[str, object]) -> list[str]:
        return [str(row[0]) for row in connection.execute(sa.text(query), params).all()]

    sangat_ids = select_ids("SELECT id FROM sangat WHERE deleted_at IS NOT NULL", {})
    sevadar_ids = select_ids(
        "SELECT id FROM sevadar WHERE deleted_at IS NOT NULL "
        "OR sangat_id IN (SELECT id FROM sangat WHERE deleted_at IS NOT NULL)",
        {},
    )
    if not sangat_ids and not sevadar_ids:
        return

    card_ids = (
        select_ids(
            "SELECT id FROM id_card WHERE sevadar_id IN "
            f"({','.join(f':sevadar_{i}' for i in range(len(sevadar_ids)))})",
            {f"sevadar_{i}": value for i, value in enumerate(sevadar_ids)},
        )
        if sevadar_ids and "id_card" in table_names
        else []
    )
    waitlist_ids = (
        select_ids(
            "SELECT id FROM waitlist_entry WHERE sangat_id IN "
            f"({','.join(f':sangat_{i}' for i in range(len(sangat_ids)))})",
            {f"sangat_{i}": value for i, value in enumerate(sangat_ids)},
        )
        if sangat_ids and "waitlist_entry" in table_names
        else []
    )
    rotation_ids = (
        select_ids(
            "SELECT id FROM rotation_proposal WHERE sangat_id IN "
            f"({','.join(f':sangat_{i}' for i in range(len(sangat_ids)))})",
            {f"sangat_{i}": value for i, value in enumerate(sangat_ids)},
        )
        if sangat_ids and "rotation_proposal" in table_names
        else []
    )
    temporary_ids = (
        select_ids(
            "SELECT id FROM temporary_attendance_subject WHERE linked_sevadar_id IN "
            f"({','.join(f':sevadar_{i}' for i in range(len(sevadar_ids)))})",
            {f"sevadar_{i}": value for i, value in enumerate(sevadar_ids)},
        )
        if sevadar_ids and "temporary_attendance_subject" in table_names
        else []
    )

    delete_rows("id_card_event", "id_card_id", card_ids)
    delete_rows("id_card_batch_item", "card_id", card_ids)
    delete_rows("id_card_batch_item", "sevadar_id", sevadar_ids)
    delete_rows("id_card", "sevadar_id", sevadar_ids)
    delete_rows(
        "hosted_guest_profile",
        "id",
        select_ids(
            "SELECT id FROM hosted_guest_profile WHERE local_sevadar_id IN "
            f"({','.join(f':sevadar_{i}' for i in range(len(sevadar_ids)))}) "
            "OR home_sevadar_id IN "
            f"({','.join(f':home_sevadar_{i}' for i in range(len(sevadar_ids)))})",
            {
                **{f"sevadar_{i}": value for i, value in enumerate(sevadar_ids)},
                **{f"home_sevadar_{i}": value for i, value in enumerate(sevadar_ids)},
            },
        )
        if sevadar_ids and "hosted_guest_profile" in table_names
        else [],
    )
    delete_rows("temporary_card_assignment", "temporary_subject_id", temporary_ids)
    delete_rows("temporary_subject_attendance", "temporary_subject_id", temporary_ids)
    delete_rows("temporary_attendance_subject", "id", temporary_ids)
    for table in (
        "seva",
        "sevadar_attendance",
        "sevadar_operational_placement",
        "sevadar_language",
        "sevadar_certificate",
        "sevadar_document",
        "emergency_contact",
        "qr_credential",
    ):
        delete_rows(table, "sevadar_id", sevadar_ids)
    delete_rows("external_identifier_alias", "entity_uuid", [*sangat_ids, *sevadar_ids])
    delete_rows("duplicate_review", "linked_sangat_id", sangat_ids)
    delete_rows("duplicate_review", "result_sangat_id", sangat_ids)
    delete_rows("waitlist_contact_attempt", "waitlist_entry_id", waitlist_ids)
    delete_rows("waitlist_seva_restriction", "waitlist_entry_id", waitlist_ids)
    delete_rows("rotation_lead_feedback", "rotation_proposal_id", rotation_ids)
    delete_rows("rotation_lead_feedback", "sangat_id", sangat_ids)
    delete_rows("rotation_proposal", "id", rotation_ids)
    delete_rows("waitlist_entry", "id", waitlist_ids)
    delete_rows("sangat_address", "sangat_id", sangat_ids)
    delete_rows("family_sangat", "sangat_id", sangat_ids)
    delete_rows("audit_log", "entity_id", [*sangat_ids, *sevadar_ids])
    delete_rows("sevadar", "id", sevadar_ids)
    delete_rows("sangat", "id", sangat_ids)


def upgrade() -> None:
    connection = op.get_bind()
    trigger_module = import_module("app.alembic.versions.0101_sevadar_photo_pointer")
    audit_module = import_module("app.services.audit_append_only")
    event_module = import_module("app.alembic.versions.0072_domain_integrity")
    trigger_module._drop_rebuild_triggers(connection)
    if connection.dialect.name in {"sqlite", "mysql"}:
        audit_module.drop_append_only_triggers(connection)
        event_module._drop_event_append_only_triggers()
    _purge_legacy_soft_deleted_people(connection)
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
    if connection.dialect.name in {"sqlite", "mysql"}:
        audit_module.create_append_only_triggers(connection)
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
