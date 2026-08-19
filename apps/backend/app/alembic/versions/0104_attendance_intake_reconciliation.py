"""Decision 022 immutable attendance intake and temporary-card lifecycle state."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from alembic import op

revision = "0104_attendance_intake_reconciliation"
down_revision = "0103_certificate_gate_review_state"
branch_labels = None
depends_on = None

TEMPORARY_CARD_TTL = timedelta(hours=24)


def _backfill_legacy_temporary_card_expiry() -> None:
    """Give pre-expiry active cards a bounded migration grace period."""
    expires_at = datetime.now(UTC).replace(tzinfo=None) + TEMPORARY_CARD_TTL
    op.get_bind().execute(
        sa.text(
            "UPDATE temporary_card_assignment SET expires_at = :expires_at "
            "WHERE status = 'ASSIGNED' AND expires_at IS NULL"
        ),
        {"expires_at": expires_at},
    )


def upgrade() -> None:
    op.add_column(
        "sevadar_attendance", sa.Column("logical_event_key", sa.String(length=255), nullable=True)
    )
    op.create_index(
        "ix_sevadar_attendance_logical_event_key",
        "sevadar_attendance",
        ["logical_event_key"],
    )
    for name, column in (
        ("source_reference", sa.Column("source_reference", sa.String(128), nullable=True)),
        (
            "assurance_state",
            sa.Column(
                "assurance_state", sa.String(24), nullable=False, server_default="PROVISIONAL"
            ),
        ),
        ("review_due_at", sa.Column("review_due_at", sa.DateTime(), nullable=True)),
        ("revision", sa.Column("revision", sa.Integer(), nullable=False, server_default="1")),
        ("purged_at", sa.Column("purged_at", sa.DateTime(), nullable=True)),
    ):
        op.add_column("temporary_attendance_subject", column)
    op.create_index(
        "ix_temp_subject_review_due",
        "temporary_attendance_subject",
        ["centre_id", "review_due_at"],
    )
    for column in (
        sa.Column("issuer_namespace", sa.String(64), nullable=False, server_default="SIMS"),
        sa.Column("event_id", sa.String(36), nullable=True),
        sa.Column("session_key", sa.String(128), nullable=True),
        sa.Column("bearer_nonce_digest", sa.String(64), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
    ):
        op.add_column("temporary_card_assignment", column)
    _backfill_legacy_temporary_card_expiry()
    op.create_index(
        "ix_temp_card_active_scope",
        "temporary_card_assignment",
        ["centre_id", "status", "expires_at"],
    )
    for column in (
        sa.Column("assignment_id", sa.String(36), nullable=True),
        sa.Column("import_batch_id", sa.String(36), nullable=True),
        sa.Column("source_row_reference", sa.String(128), nullable=True),
        sa.Column("logical_event_key", sa.String(255), nullable=True),
        sa.Column("subject_link_id", sa.String(36), nullable=True),
    ):
        op.add_column("temporary_subject_attendance", column)
    for name, column in (
        ("ix_temp_attendance_assignment_id", ["assignment_id"]),
        ("ix_temp_attendance_import_batch_id", ["import_batch_id"]),
        ("ix_temp_attendance_logical_event_key", ["logical_event_key"]),
        ("ix_temp_attendance_subject_link_id", ["subject_link_id"]),
    ):
        op.create_index(name, "temporary_subject_attendance", column)

    op.create_table(
        "attendance_import_batch",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("source_system", sa.String(64), nullable=False),
        sa.Column("source_issuer", sa.String(128), nullable=False),
        sa.Column("source_file_hash", sa.String(64), nullable=False),
        sa.Column("source_revision", sa.String(128), nullable=False),
        sa.Column("centre_id", sa.String(36), nullable=False),
        sa.Column("intent", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("valid_count", sa.Integer(), nullable=False),
        sa.Column("invalid_count", sa.Integer(), nullable=False),
        sa.Column("submitted_at", sa.DateTime(), nullable=False),
        sa.Column("validated_at", sa.DateTime(), nullable=True),
        sa.Column("published_at", sa.DateTime(), nullable=True),
        sa.Column("closed_at", sa.DateTime(), nullable=True),
        sa.Column("actor_user_id", sa.String(36), nullable=False),
        sa.Column("manifest_json", sa.Text(), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["centre_id"], ["centre.id"]),
        sa.ForeignKeyConstraint(["actor_user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "centre_id",
            "source_issuer",
            "source_revision",
            name="uq_attendance_import_source_revision",
        ),
    )
    op.create_index(
        "ix_attendance_import_centre_status",
        "attendance_import_batch",
        ["centre_id", "status"],
    )

    op.create_table(
        "attendance_intake_record",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("batch_id", sa.String(36), nullable=False),
        sa.Column("centre_id", sa.String(36), nullable=False),
        sa.Column("source_row_reference", sa.String(128), nullable=False),
        sa.Column("source_revision", sa.String(128), nullable=False),
        sa.Column("supersedes_record_id", sa.String(36), nullable=True),
        sa.Column("raw_first_name", sa.String(100), nullable=True),
        sa.Column("raw_last_name", sa.String(255), nullable=True),
        sa.Column("raw_mobile", sa.String(64), nullable=True),
        sa.Column("raw_email", sa.String(255), nullable=True),
        sa.Column("normalised_name", sa.String(356), nullable=True),
        sa.Column("normalised_mobile", sa.String(32), nullable=True),
        sa.Column("normalised_email", sa.String(255), nullable=True),
        sa.Column("raw_payload_json", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("validation_warnings_json", sa.Text(), nullable=False),
        sa.Column("event_time", sa.DateTime(), nullable=True),
        sa.Column("event_end_time", sa.DateTime(), nullable=True),
        sa.Column("logical_event_key", sa.String(255), nullable=False),
        sa.Column("state", sa.String(32), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("current_decision_id", sa.String(36), nullable=True),
        sa.Column("purge_after", sa.DateTime(), nullable=True),
        sa.Column("purged_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["batch_id"], ["attendance_import_batch.id"]),
        sa.ForeignKeyConstraint(["centre_id"], ["centre.id"]),
        sa.ForeignKeyConstraint(["supersedes_record_id"], ["attendance_intake_record.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "batch_id", "source_row_reference", name="uq_attendance_intake_batch_row"
        ),
    )
    op.create_index(
        "ix_attendance_intake_centre_state", "attendance_intake_record", ["centre_id", "state"]
    )
    op.create_index(
        "ix_attendance_intake_batch_state", "attendance_intake_record", ["batch_id", "state"]
    )

    op.create_table(
        "attendance_reconciliation_decision",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("intake_record_id", sa.String(36), nullable=False),
        sa.Column("decision", sa.String(32), nullable=False),
        sa.Column("target_kind", sa.String(16), nullable=True),
        sa.Column("target_id", sa.String(36), nullable=True),
        sa.Column("expected_row_version", sa.Integer(), nullable=False),
        sa.Column("row_version_after", sa.Integer(), nullable=False),
        sa.Column("decision_key", sa.String(64), nullable=False),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("previous_decision_id", sa.String(36), nullable=True),
        sa.Column("evidence_snapshot_json", sa.Text(), nullable=False),
        sa.Column("actor_user_id", sa.String(36), nullable=False),
        sa.ForeignKeyConstraint(["intake_record_id"], ["attendance_intake_record.id"]),
        sa.ForeignKeyConstraint(["actor_user_id"], ["user.id"]),
        sa.ForeignKeyConstraint(
            ["previous_decision_id"], ["attendance_reconciliation_decision.id"]
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("decision_key", name="uq_attendance_decision_key"),
    )
    op.create_index(
        "ix_attendance_decision_record",
        "attendance_reconciliation_decision",
        ["intake_record_id", "created_at"],
    )
    with op.batch_alter_table("attendance_intake_record") as batch_op:
        batch_op.create_foreign_key(
            "fk_attendance_intake_current_decision",
            "attendance_reconciliation_decision",
            ["current_decision_id"],
            ["id"],
        )

    op.create_table(
        "attendance_match_candidate",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("intake_record_id", sa.String(36), nullable=False),
        sa.Column("target_kind", sa.String(16), nullable=False),
        sa.Column("target_id", sa.String(36), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("signals_json", sa.Text(), nullable=False),
        sa.Column("algorithm_version", sa.String(32), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("generated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["intake_record_id"], ["attendance_intake_record.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "intake_record_id", "target_kind", "target_id", name="uq_intake_candidate"
        ),
    )
    op.create_index(
        "ix_attendance_candidate_record_score",
        "attendance_match_candidate",
        ["intake_record_id", "score"],
    )

    op.create_table(
        "attendance_subject_link",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("intake_record_id", sa.String(36), nullable=False),
        sa.Column("attendance_id", sa.String(36), nullable=False),
        sa.Column("subject_kind", sa.String(16), nullable=False),
        sa.Column("subject_id", sa.String(36), nullable=False),
        sa.Column("source_decision_id", sa.String(36), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["intake_record_id"], ["attendance_intake_record.id"]),
        sa.ForeignKeyConstraint(["source_decision_id"], ["attendance_reconciliation_decision.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("intake_record_id", name="uq_attendance_subject_link_record"),
    )
    op.create_index(
        "ix_attendance_subject_link_attendance_id", "attendance_subject_link", ["attendance_id"]
    )
    op.create_index(
        "ix_attendance_subject_link_subject_id", "attendance_subject_link", ["subject_id"]
    )

    op.create_table(
        "attendance_bulk_operation",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("centre_id", sa.String(36), nullable=False),
        sa.Column("actor_user_id", sa.String(36), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("idempotency_key_digest", sa.String(64), nullable=False),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("selection_json", sa.Text(), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("fence", sa.Integer(), nullable=False),
        sa.Column("result_json", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["centre_id"], ["centre.id"]),
        sa.ForeignKeyConstraint(["actor_user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "centre_id", "idempotency_key_digest", name="uq_attendance_bulk_operation"
        ),
    )
    op.create_index(
        "ix_attendance_bulk_centre_status", "attendance_bulk_operation", ["centre_id", "status"]
    )

    op.create_table(
        "attendance_bulk_chunk",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("operation_id", sa.String(36), nullable=False),
        sa.Column("chunk_number", sa.Integer(), nullable=False),
        sa.Column("row_ids_json", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("lease_owner", sa.String(128), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(), nullable=True),
        sa.Column("fence", sa.Integer(), nullable=False),
        sa.Column("outcome_json", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["operation_id"], ["attendance_bulk_operation.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("operation_id", "chunk_number", name="uq_attendance_bulk_chunk"),
    )
    op.create_index(
        "ix_attendance_bulk_chunk_operation_id", "attendance_bulk_chunk", ["operation_id"]
    )

    op.create_table(
        "temporary_card_operation",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("centre_id", sa.String(36), nullable=False),
        sa.Column("operation_kind", sa.String(32), nullable=False),
        sa.Column("idempotency_key_digest", sa.String(64), nullable=False),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("result_json", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["centre_id"], ["centre.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "centre_id", "operation_kind", "idempotency_key_digest", name="uq_temp_card_operation"
        ),
    )

    op.create_table(
        "temporary_card_transition",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("assignment_id", sa.String(36), nullable=False),
        sa.Column("transition", sa.String(16), nullable=False),
        sa.Column("from_status", sa.String(16), nullable=False),
        sa.Column("to_status", sa.String(16), nullable=False),
        sa.Column("operation_key_digest", sa.String(64), nullable=False),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("actor_user_id", sa.String(36), nullable=False),
        sa.Column("result_json", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["assignment_id"], ["temporary_card_assignment.id"]),
        sa.ForeignKeyConstraint(["actor_user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "assignment_id", "operation_key_digest", name="uq_temp_card_transition"
        ),
    )
    op.create_index(
        "ix_temporary_card_transition_assignment_id", "temporary_card_transition", ["assignment_id"]
    )


def downgrade() -> None:
    for table in (
        "temporary_card_transition",
        "temporary_card_operation",
        "attendance_bulk_chunk",
        "attendance_bulk_operation",
        "attendance_subject_link",
        "attendance_match_candidate",
    ):
        op.drop_table(table)
    with op.batch_alter_table("attendance_intake_record") as batch_op:
        batch_op.drop_constraint("fk_attendance_intake_current_decision", type_="foreignkey")
    for table in (
        "attendance_reconciliation_decision",
        "attendance_intake_record",
        "attendance_import_batch",
    ):
        op.drop_table(table)
    for name in (
        "ix_temp_attendance_subject_link_id",
        "ix_temp_attendance_logical_event_key",
        "ix_temp_attendance_import_batch_id",
        "ix_temp_attendance_assignment_id",
    ):
        op.drop_index(name, table_name="temporary_subject_attendance")
    for column in (
        "subject_link_id",
        "logical_event_key",
        "source_row_reference",
        "import_batch_id",
        "assignment_id",
    ):
        op.drop_column("temporary_subject_attendance", column)
    op.drop_index("ix_temp_card_active_scope", table_name="temporary_card_assignment")
    for column in (
        "revision",
        "expires_at",
        "bearer_nonce_digest",
        "session_key",
        "event_id",
        "issuer_namespace",
    ):
        op.drop_column("temporary_card_assignment", column)
    op.drop_index("ix_temp_subject_review_due", table_name="temporary_attendance_subject")
    for column in ("purged_at", "revision", "review_due_at", "assurance_state", "source_reference"):
        op.drop_column("temporary_attendance_subject", column)
    op.drop_index("ix_sevadar_attendance_logical_event_key", table_name="sevadar_attendance")
    op.drop_column("sevadar_attendance", "logical_event_key")
