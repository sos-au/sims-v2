"""Manual attendance review queue.

Adds ``attendance_review_entry`` for manual entries that wait for an approver,
``sevadar_attendance.back_dated``, and the review settings: two limits, each with an
on/off switch that starts off. A downgrade refuses while any review entry exists,
because the older schema has no place for them.

Revision ID: 0146_manual_attendance_review
Revises: 0145_role_all_centres
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0146_manual_attendance_review"
down_revision = "0145_role_all_centres"
branch_labels = None
depends_on = None

TABLE = "attendance_review_entry"
INDEXES = (
    ("ix_attendance_review_entry_centre_status", ["centre_id", "status"]),
    ("ix_attendance_review_entry_requester_status", ["requested_by", "status"]),
    ("ix_attendance_review_entry_sevadar_id", ["sevadar_id"]),
    ("ix_attendance_review_entry_attendance_id", ["attendance_id"]),
)
SETTINGS = (
    ("00000000-0000-7000-8000-000000014601", "attendance.manual.max_days_back", 10),
    ("00000000-0000-7000-8000-000000014602", "attendance.manual.max_entries_per_day", 10),
    ("00000000-0000-7000-8000-000000014603", "attendance.manual.max_days_back_enabled", 0),
    (
        "00000000-0000-7000-8000-000000014604",
        "attendance.manual.max_entries_per_day_enabled",
        0,
    ),
)


def _review_columns() -> list[sa.Column]:
    return [
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("centre_id", sa.String(36), nullable=False),
        sa.Column("sevadar_id", sa.String(36), nullable=False),
        sa.Column("start_time", sa.DateTime(), nullable=False),
        sa.Column("end_time", sa.DateTime(), nullable=True),
        sa.Column("event_time", sa.DateTime(), nullable=False),
        sa.Column("event_end_time", sa.DateTime(), nullable=True),
        sa.Column("business_day", sa.Date(), nullable=False),
        sa.Column("seva_area_id", sa.String(36), nullable=True),
        sa.Column("scheduled_time", sa.DateTime(), nullable=True),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("days_back", sa.Integer(), nullable=False),
        sa.Column("limit_days", sa.Integer(), nullable=False),
        sa.Column("back_dated", sa.Boolean(), nullable=False),
        sa.Column("over_daily_cap", sa.Boolean(), nullable=False),
        sa.Column("daily_count", sa.Integer(), nullable=False),
        sa.Column("daily_cap", sa.Integer(), nullable=False),
        sa.Column("route", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("requested_by", sa.String(36), nullable=False),
        sa.Column("requested_at", sa.DateTime(), nullable=False),
        sa.Column("decided_by", sa.String(36), nullable=True),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.Column("decision_note", sa.String(500), nullable=True),
        sa.Column("decision_note_shared", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("attendance_id", sa.String(36), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
    ]


def _create_review_table() -> None:
    op.create_table(
        TABLE,
        *_review_columns(),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["centre_id"], ["centre.id"]),
        sa.ForeignKeyConstraint(["sevadar_id"], ["sevadar.id"]),
        sa.ForeignKeyConstraint(["seva_area_id"], ["seva_area.id"]),
        sa.ForeignKeyConstraint(["requested_by"], ["user.id"]),
        sa.ForeignKeyConstraint(["decided_by"], ["user.id"]),
        sa.ForeignKeyConstraint(["attendance_id"], ["sevadar_attendance.id"]),
        sa.CheckConstraint(
            "route IN ('QUEUED', 'DIRECT')", name="ck_attendance_review_entry_route"
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'APPROVED', 'REJECTED')",
            name="ck_attendance_review_entry_status",
        ),
    )
    for name, columns in INDEXES:
        op.create_index(name, TABLE, columns)


def _seed_settings() -> None:
    for setting_id, key, value in SETTINGS:
        op.get_bind().execute(
            sa.text(
                "INSERT INTO system_setting (id, key, value_int, created_at, updated_at) "
                "SELECT :id, :key, :value, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP "
                "WHERE NOT EXISTS (SELECT 1 FROM system_setting WHERE key = :key)"
            ),
            {"id": setting_id, "key": key, "value": value},
        )


def upgrade() -> None:
    _create_review_table()
    # Plain ADD COLUMN: a batch rebuild would drop the triggers on this table.
    op.add_column(
        "sevadar_attendance",
        sa.Column("back_dated", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    _seed_settings()


def downgrade() -> None:
    bind = op.get_bind()
    count = bind.execute(sa.text(f"SELECT COUNT(*) FROM {TABLE}")).scalar_one()
    if count:
        noun = "entry exists" if count == 1 else "entries exist"
        raise RuntimeError(
            f"Cannot downgrade 0146: {count} attendance approval {noun}, waiting or "
            "decided. The older schema cannot keep them. Export or delete those entries "
            "first, then run the downgrade again."
        )
    for _setting_id, key, _value in SETTINGS:
        bind.execute(sa.text("DELETE FROM system_setting WHERE key = :key"), {"key": key})
    for name, _columns in INDEXES:
        op.drop_index(name, table_name=TABLE)
    op.drop_table(TABLE)
    op.drop_column("sevadar_attendance", "back_dated")
