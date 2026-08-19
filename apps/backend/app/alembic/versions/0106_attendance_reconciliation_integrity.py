"""Add idempotency and canonical imported attendance identity constraints."""

from __future__ import annotations

import hashlib
import json

import sqlalchemy as sa
from alembic import op

revision = "0106_attendance_reconciliation_integrity"
down_revision = "0105_attendance_csv_staging_columns"
branch_labels = None
depends_on = None


def _payload_hash(row) -> str:
    payload = {
        "expected_row_version": row.expected_row_version,
        "decision": row.decision,
        "target_kind": row.target_kind,
        "target_id": row.target_id,
        "reason": row.reason,
    }
    encoded = json.dumps(
        payload, ensure_ascii=True, sort_keys=True, default=str, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def upgrade() -> None:
    op.add_column(
        "attendance_reconciliation_decision",
        sa.Column("payload_hash", sa.String(64), nullable=False, server_default=""),
    )
    bind = op.get_bind()
    decisions = bind.execute(
        sa.text(
            "SELECT id, expected_row_version, decision, target_kind, target_id, reason "
            "FROM attendance_reconciliation_decision"
        )
    ).all()
    for row in decisions:
        bind.execute(
            sa.text(
                "UPDATE attendance_reconciliation_decision SET payload_hash = :payload_hash "
                "WHERE id = :id"
            ),
            {"id": row.id, "payload_hash": _payload_hash(row)},
        )
    for table in ("sevadar_attendance", "temporary_subject_attendance"):
        op.add_column(table, sa.Column("source_issuer", sa.String(128), nullable=True))
    op.add_column("attendance_subject_link", sa.Column("centre_id", sa.String(36), nullable=True))
    op.add_column(
        "attendance_subject_link", sa.Column("source_issuer", sa.String(128), nullable=True)
    )
    op.add_column(
        "attendance_subject_link", sa.Column("logical_event_key", sa.String(255), nullable=True)
    )

    bind.execute(
        sa.text(
            "UPDATE sevadar_attendance SET source_issuer = ("
            "SELECT source_issuer FROM attendance_import_batch "
            "WHERE attendance_import_batch.id = sevadar_attendance.import_batch_id) "
            "WHERE import_batch_id IS NOT NULL"
        )
    )
    bind.execute(
        sa.text(
            "UPDATE temporary_subject_attendance SET source_issuer = ("
            "SELECT source_issuer FROM attendance_import_batch "
            "WHERE attendance_import_batch.id = temporary_subject_attendance.import_batch_id) "
            "WHERE import_batch_id IS NOT NULL"
        )
    )
    bind.execute(
        sa.text(
            "UPDATE attendance_subject_link SET "
            "centre_id = (SELECT centre_id FROM attendance_intake_record "
            "             WHERE attendance_intake_record.id = "
            "                   attendance_subject_link.intake_record_id), "
            "source_issuer = (SELECT b.source_issuer FROM attendance_import_batch b "
            "                 JOIN attendance_intake_record r ON r.batch_id = b.id "
            "                 WHERE r.id = attendance_subject_link.intake_record_id), "
            "logical_event_key = (SELECT logical_event_key FROM attendance_intake_record "
            "                     WHERE attendance_intake_record.id = "
            "                           attendance_subject_link.intake_record_id)"
        )
    )
    duplicate = bind.execute(
        sa.text(
            "SELECT centre_id, source_issuer, logical_event_key, COUNT(*) AS row_count "
            "FROM attendance_subject_link "
            "WHERE centre_id IS NOT NULL AND source_issuer IS NOT NULL "
            "AND logical_event_key IS NOT NULL "
            "GROUP BY centre_id, source_issuer, logical_event_key "
            "HAVING COUNT(*) > 1 LIMIT 1"
        )
    ).first()
    if duplicate is not None:
        raise RuntimeError(
            "Cannot enforce canonical attendance identity: "
            f"centre_id={duplicate.centre_id} source_issuer={duplicate.source_issuer} "
            f"logical_event_key={duplicate.logical_event_key} count={duplicate.row_count}"
        )
    mismatch = bind.execute(
        sa.text(
            "SELECT l.id, l.centre_id AS link_centre_id, r.centre_id AS record_centre_id "
            "FROM attendance_subject_link l "
            "JOIN attendance_intake_record r ON r.id = l.intake_record_id "
            "WHERE l.centre_id != r.centre_id LIMIT 1"
        )
    ).first()
    if mismatch is not None:
        raise RuntimeError(
            "Cannot enforce attendance subject centre scope: "
            f"link_id={mismatch.id} link_centre_id={mismatch.link_centre_id} "
            f"record_centre_id={mismatch.record_centre_id}"
        )
    with op.batch_alter_table("attendance_intake_record") as batch_op:
        batch_op.create_unique_constraint("uq_attendance_intake_id_centre", ["id", "centre_id"])
    with op.batch_alter_table("attendance_subject_link") as batch_op:
        for column, length in (
            ("centre_id", 36),
            ("source_issuer", 128),
            ("logical_event_key", 255),
        ):
            batch_op.alter_column(
                column,
                existing_type=sa.String(length),
                nullable=False,
            )
        batch_op.create_foreign_key(
            "fk_attendance_subject_link_centre",
            "centre",
            ["centre_id"],
            ["id"],
        )
        batch_op.create_foreign_key(
            "fk_attendance_subject_link_record_centre",
            "attendance_intake_record",
            ["intake_record_id", "centre_id"],
            ["id", "centre_id"],
        )

    op.create_index(
        "uq_attendance_subject_link_event",
        "attendance_subject_link",
        ["centre_id", "source_issuer", "logical_event_key"],
        unique=True,
    )
    for table, column in (
        ("sevadar_attendance", "source_issuer"),
        ("temporary_subject_attendance", "source_issuer"),
        ("attendance_subject_link", "centre_id"),
        ("attendance_subject_link", "source_issuer"),
        ("attendance_subject_link", "logical_event_key"),
    ):
        op.create_index(f"ix_{table}_{column}", table, [column])


def downgrade() -> None:
    with op.batch_alter_table("attendance_subject_link") as batch_op:
        batch_op.drop_constraint("fk_attendance_subject_link_record_centre", type_="foreignkey")
        batch_op.drop_constraint("fk_attendance_subject_link_centre", type_="foreignkey")
    with op.batch_alter_table("attendance_intake_record") as batch_op:
        batch_op.drop_constraint("uq_attendance_intake_id_centre", type_="unique")
    op.drop_index(
        "ix_attendance_subject_link_logical_event_key", table_name="attendance_subject_link"
    )
    op.drop_index("ix_attendance_subject_link_source_issuer", table_name="attendance_subject_link")
    op.drop_index("ix_attendance_subject_link_centre_id", table_name="attendance_subject_link")
    op.drop_index(
        "ix_temporary_subject_attendance_source_issuer", table_name="temporary_subject_attendance"
    )
    op.drop_index("ix_sevadar_attendance_source_issuer", table_name="sevadar_attendance")
    op.drop_index("uq_attendance_subject_link_event", table_name="attendance_subject_link")
    for table, column in (
        ("attendance_subject_link", "logical_event_key"),
        ("attendance_subject_link", "source_issuer"),
        ("attendance_subject_link", "centre_id"),
        ("temporary_subject_attendance", "source_issuer"),
        ("sevadar_attendance", "source_issuer"),
    ):
        op.drop_column(table, column)
    op.drop_column("attendance_reconciliation_decision", "payload_hash")
