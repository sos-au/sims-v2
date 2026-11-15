"""Attendance import fixes: person grouping, reversible links, import actions, permissions.

Adds the intake columns for person grouping, corrected values and contractor
tagging. Link uniqueness now applies to ACTIVE links only, so an undone match can
be matched again. The queue refuses two live rows for one check-in. The durable
bulk tables go, replaced by one import action table. Five import permissions go
to NATIONAL_ADMIN only.

Revision ID: 0148_attendance_import_fixes
Revises: 0147_check_in_active_seva_rule
"""

from __future__ import annotations

import hashlib
import uuid
from importlib import import_module

import sqlalchemy as sa
from alembic import op

from app.core.time import utc_now
from app.models.role_enum import permission_id

revision = "0148_attendance_import_fixes"
down_revision = "0147_check_in_active_seva_rule"
branch_labels = None
depends_on = None

BACKFILL_PAGE = 500
# Frozen here so this revision does not change when the live catalogue changes.
PERMISSION_DESCRIPTIONS = {
    "attendance_import.read": "See the attendance import queue and its rows",
    "attendance_import.upload": "Upload attendance import files",
    "attendance_import.match": "Match, undo and rematch imported attendance rows",
    "attendance_import.delete": "Delete and restore imported attendance rows",
    "attendance_import.bulk": "Use bulk actions on imported attendance rows",
}
BULK_TABLES = ("attendance_bulk_operation", "attendance_bulk_chunk")
TRIGGERED_TABLES = (
    "attendance_match_candidate",
    "attendance_intake_record",
    "attendance_subject_link",
    "attendance_reconciliation_decision",
)
INTAKE_COLUMNS: list[tuple[str, sa.types.TypeEngine, bool, str | None]] = [
    ("source_issuer", sa.String(128), True, None),
    ("person_key", sa.String(64), True, None),
    ("likely_contractor", sa.Boolean(), False, "0"),
    ("likely_contractor_source", sa.String(16), True, None),
    ("corrected_first_name", sa.String(100), True, None),
    ("corrected_last_name", sa.String(255), True, None),
    ("corrected_mobile", sa.String(64), True, None),
    ("corrected_email", sa.String(255), True, None),
    ("corrected_normalised_name", sa.String(356), True, None),
    ("corrected_normalised_mobile", sa.String(32), True, None),
    ("corrected_normalised_email", sa.String(255), True, None),
]
LIVE_EVENT_PREDICATE = "state NOT IN ('SUPERSEDED', 'WITHDRAWN')"


def _text(value: str | None) -> str:
    return " ".join(value.casefold().split()) if value else ""


def _mobile9(value: str | None) -> str:
    if not value or any(char.isalpha() for char in value):
        return ""
    digits = "".join(char for char in value if char in "0123456789")
    return digits[-9:] if len(digits) >= 9 else ""


def _person_key(
    record_id: str,
    *,
    first: str | None,
    last: str | None,
    mobile: str | None,
    raw_email: str | None,
    corrected_first: str | None,
    corrected_last: str | None,
    corrected_mobile: str | None,
    corrected_email: str | None,
) -> str:
    mobile9 = _mobile9(mobile)
    parts = [
        _text(first),
        _text(last),
        mobile9,
        _text(corrected_first),
        _text(corrected_last),
        _mobile9(corrected_mobile),
        (corrected_email or "").casefold().strip(),
    ]
    if mobile9 == "" and (raw_email or "").casefold().strip() == "":
        parts.append(record_id)
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def _restore_updated_at_triggers(tables: tuple[str, ...] = TRIGGERED_TABLES) -> None:
    module = import_module("app.alembic.versions.0049_updated_at_authority")
    for table in tables:
        op.execute(f'DROP TRIGGER IF EXISTS "trg_{table}_updated_at"')
        op.execute(f'DROP TRIGGER IF EXISTS "trg_{table}_updated_at_not_null"')
        op.execute(module._sqlite_null_trigger(table))
        op.execute(module._sqlite_trigger(table, strict=True))


def _role_id(name: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"sims:role:{name}"))


def _grant_permissions(bind: sa.Connection) -> None:
    now = utc_now()
    admin_id = _role_id("NATIONAL_ADMIN")
    for code, description in PERMISSION_DESCRIPTIONS.items():
        bind.execute(
            sa.text(
                "INSERT INTO permission (id, code, module, description, created_at, updated_at) "
                "SELECT :id, :code, 'attendance_import', :description, :now, :now "
                "WHERE NOT EXISTS (SELECT 1 FROM permission WHERE id = :id)"
            ),
            {"id": permission_id(code), "code": code, "description": description, "now": now},
        )
        bind.execute(
            sa.text(
                "INSERT INTO role_permission (role_id, permission_id) "
                "SELECT :role_id, :permission_id WHERE EXISTS "
                "(SELECT 1 FROM role WHERE id = :role_id) AND NOT EXISTS "
                "(SELECT 1 FROM role_permission "
                "WHERE role_id = :role_id AND permission_id = :permission_id)"
            ),
            {"role_id": admin_id, "permission_id": permission_id(code)},
        )
    bind.execute(sa.text("UPDATE role SET version = version + 1 WHERE id = :id"), {"id": admin_id})


def _remove_permissions(bind: sa.Connection) -> None:
    ids = [permission_id(code) for code in PERMISSION_DESCRIPTIONS]
    for table, column in (("role_permission", "permission_id"), ("permission", "id")):
        statement = sa.text(f"DELETE FROM {table} WHERE {column} IN :ids").bindparams(
            sa.bindparam("ids", expanding=True)
        )
        bind.execute(statement, {"ids": ids})
    bind.execute(
        sa.text("UPDATE role SET version = version + 1 WHERE id = :id"),
        {"id": _role_id("NATIONAL_ADMIN")},
    )


def _backfill_intake(bind: sa.Connection) -> None:
    bind.execute(
        sa.text(
            "UPDATE attendance_intake_record SET source_issuer = ("
            "SELECT source_issuer FROM attendance_import_batch "
            "WHERE attendance_import_batch.id = attendance_intake_record.batch_id)"
        )
    )
    last_id = ""
    while True:
        rows = bind.execute(
            sa.text(
                "SELECT id, raw_first_name, raw_last_name, raw_mobile, raw_email, "
                "corrected_first_name, corrected_last_name, corrected_mobile, corrected_email "
                "FROM attendance_intake_record WHERE id > :last_id ORDER BY id LIMIT :page"
            ),
            {"last_id": last_id, "page": BACKFILL_PAGE},
        ).all()
        if not rows:
            return
        for row in rows:
            key = _person_key(
                row.id,
                first=row.raw_first_name,
                last=row.raw_last_name,
                mobile=row.raw_mobile,
                raw_email=row.raw_email,
                corrected_first=row.corrected_first_name,
                corrected_last=row.corrected_last_name,
                corrected_mobile=row.corrected_mobile,
                corrected_email=row.corrected_email,
            )
            bind.execute(
                sa.text("UPDATE attendance_intake_record SET person_key = :key WHERE id = :id"),
                {"key": key, "id": row.id},
            )
        last_id = rows[-1].id


def _create_action_table() -> None:
    op.create_table(
        "attendance_import_action",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("centre_id", sa.String(36), nullable=False),
        sa.Column("actor_user_id", sa.String(36), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("target_id", sa.String(36), nullable=True),
        sa.Column("summary_json", sa.Text(), nullable=False),
        sa.Column("undone_at", sa.DateTime(), nullable=True),
        sa.Column("undone_by", sa.String(36), nullable=True),
        sa.Column("undo_of_action_id", sa.String(36), nullable=True),
        sa.ForeignKeyConstraint(["centre_id"], ["centre.id"]),
        sa.ForeignKeyConstraint(["actor_user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_attendance_import_action_centre",
        "attendance_import_action",
        ["centre_id", "created_at"],
    )


def _create_bulk_tables() -> None:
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


def _refuse_duplicate_live_events(bind: sa.Connection) -> None:
    groups = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM (SELECT 1 FROM attendance_intake_record r "
            "JOIN attendance_import_batch b ON b.id = r.batch_id "
            "WHERE r.state NOT IN ('SUPERSEDED', 'WITHDRAWN') "
            "GROUP BY r.centre_id, b.source_issuer, r.logical_event_key HAVING COUNT(*) > 1)"
        )
    ).scalar_one()
    if groups:
        raise RuntimeError(
            f"Cannot upgrade to 0148 because {groups} group(s) of import rows record the same "
            "check-in more than once. Resolve the live duplicates (mark them superseded or "
            "withdrawn) before upgrading."
        )


def upgrade() -> None:
    bind = op.get_bind()
    _refuse_duplicate_live_events(bind)
    _create_action_table()
    for name, type_, nullable, default in INTAKE_COLUMNS:
        op.add_column(
            "attendance_intake_record",
            sa.Column(name, type_, nullable=nullable, server_default=default),
        )
    op.add_column(
        "attendance_match_candidate", sa.Column("value_set", sa.String(16), nullable=True)
    )
    op.add_column(
        "attendance_subject_link",
        sa.Column("created_attendance", sa.Boolean(), nullable=False, server_default="1"),
    )
    with op.batch_alter_table("attendance_reconciliation_decision") as batch_op:
        batch_op.add_column(sa.Column("action_id", sa.String(36), nullable=True))
        batch_op.create_foreign_key(
            "fk_attendance_decision_action",
            "attendance_import_action",
            ["action_id"],
            ["id"],
        )
    op.create_index(
        "ix_attendance_reconciliation_decision_action_id",
        "attendance_reconciliation_decision",
        ["action_id"],
    )
    with op.batch_alter_table("attendance_subject_link") as batch_op:
        batch_op.drop_constraint("uq_attendance_subject_link_record", type_="unique")
    op.drop_index("uq_attendance_subject_link_event", table_name="attendance_subject_link")
    op.create_index(
        "uq_attendance_subject_link_record",
        "attendance_subject_link",
        ["intake_record_id"],
        unique=True,
        sqlite_where=sa.text("state = 'ACTIVE'"),
    )
    op.create_index(
        "uq_attendance_subject_link_event",
        "attendance_subject_link",
        ["centre_id", "source_issuer", "logical_event_key"],
        unique=True,
        sqlite_where=sa.text("state = 'ACTIVE'"),
    )
    with op.batch_alter_table("attendance_intake_record") as batch_op:
        batch_op.drop_constraint("uq_attendance_intake_batch_row", type_="unique")
    op.create_index(
        "uq_attendance_intake_batch_event",
        "attendance_intake_record",
        ["batch_id", "logical_event_key"],
        unique=True,
        sqlite_where=sa.text(LIVE_EVENT_PREDICATE),
    )
    _backfill_intake(bind)
    op.create_index(
        "ix_attendance_intake_centre_person",
        "attendance_intake_record",
        ["centre_id", "person_key"],
    )
    op.create_index(
        "uq_attendance_intake_event_active",
        "attendance_intake_record",
        ["centre_id", "source_issuer", "logical_event_key"],
        unique=True,
        sqlite_where=sa.text(LIVE_EVENT_PREDICATE),
    )
    op.drop_table("attendance_bulk_chunk")
    op.drop_table("attendance_bulk_operation")
    _grant_permissions(bind)
    _restore_updated_at_triggers()


def _refuse_if_new_data_exists(bind: sa.Connection) -> None:
    reversed_links = bind.execute(
        sa.text("SELECT COUNT(*) FROM attendance_subject_link WHERE state != 'ACTIVE'")
    ).scalar_one()
    if reversed_links:
        raise RuntimeError(
            f"Cannot downgrade 0148 because {reversed_links} reversed attendance link(s) exist. "
            "The older schema allows one link per row. Restore the database from the backup "
            "taken before the upgrade instead of downgrading."
        )
    repeated_ids = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM (SELECT 1 FROM attendance_intake_record "
            "GROUP BY batch_id, source_row_reference HAVING COUNT(*) > 1)"
        )
    ).scalar_one()
    if repeated_ids:
        raise RuntimeError(
            f"Cannot downgrade 0148 because {repeated_ids} upload(s) hold the same source ID "
            "at more than one check-in. The older schema allows one row per ID in an upload. "
            "Restore the database from the backup taken before the upgrade instead of "
            "downgrading."
        )
    recorded = bind.execute(
        sa.text("SELECT COUNT(*) FROM attendance_intake_record WHERE state = 'ALREADY_RECORDED'")
    ).scalar_one()
    if recorded:
        raise RuntimeError(
            f"Cannot downgrade 0148 because {recorded} import row(s) are already recorded. "
            "The older code cannot read that state. Restore the database from the backup "
            "taken before the upgrade instead of downgrading."
        )


def downgrade() -> None:
    bind = op.get_bind()
    _refuse_if_new_data_exists(bind)
    _remove_permissions(bind)
    _create_bulk_tables()
    op.drop_index("uq_attendance_intake_event_active", table_name="attendance_intake_record")
    op.drop_index("uq_attendance_intake_batch_event", table_name="attendance_intake_record")
    op.drop_index("ix_attendance_intake_centre_person", table_name="attendance_intake_record")
    op.drop_index("uq_attendance_subject_link_event", table_name="attendance_subject_link")
    op.drop_index("uq_attendance_subject_link_record", table_name="attendance_subject_link")
    op.create_index(
        "uq_attendance_subject_link_event",
        "attendance_subject_link",
        ["centre_id", "source_issuer", "logical_event_key"],
        unique=True,
    )
    with op.batch_alter_table("attendance_subject_link") as batch_op:
        batch_op.create_unique_constraint("uq_attendance_subject_link_record", ["intake_record_id"])
        batch_op.drop_column("created_attendance")
    op.drop_index(
        "ix_attendance_reconciliation_decision_action_id",
        table_name="attendance_reconciliation_decision",
    )
    with op.batch_alter_table("attendance_reconciliation_decision") as batch_op:
        batch_op.drop_constraint("fk_attendance_decision_action", type_="foreignkey")
        batch_op.drop_column("action_id")
    with op.batch_alter_table("attendance_match_candidate") as batch_op:
        batch_op.drop_column("value_set")
    with op.batch_alter_table("attendance_intake_record") as batch_op:
        batch_op.create_unique_constraint(
            "uq_attendance_intake_batch_row", ["batch_id", "source_row_reference"]
        )
        for name, _type, _nullable, _default in reversed(INTAKE_COLUMNS):
            batch_op.drop_column(name)
    op.drop_index("ix_attendance_import_action_centre", table_name="attendance_import_action")
    op.drop_table("attendance_import_action")
    _restore_updated_at_triggers((*TRIGGERED_TABLES, *BULK_TABLES))
