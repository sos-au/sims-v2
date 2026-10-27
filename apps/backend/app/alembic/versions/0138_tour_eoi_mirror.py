"""Mirror tour-eoi submissions, form questions and sync runs (Decision 038).

Adds ``tour_eoi_submission``, ``tour_eoi_question`` and ``tour_eoi_sync_run``
for the pull sync from the tour-eoi integration API, and seeds the
``tour_eoi.read`` / ``tour_eoi.sync`` permissions. Remote timestamps and run
times are DATETIME(6) on MySQL so they round-trip exactly and re-syncing the
same snapshot is a no-op. The signed-bundle tables from revisions 0042/0043
are untouched.

Revision ID: 0138_tour_eoi_mirror
Revises: 0137_sangat_attendance_delete_permission
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

from app.models.role_enum import permission_id
from app.models.user import Permission, RolePermission
from app.services.auth import seed_permissions

revision = "0138_tour_eoi_mirror"
down_revision = "0137_sangat_attendance_delete_permission"
branch_labels = None
depends_on = None

TOUR_EOI_PERMISSIONS = ["tour_eoi.read", "tour_eoi.sync"]


def _instant() -> sa.types.TypeEngine:
    return sa.DateTime(timezone=True).with_variant(mysql.DATETIME(fsp=6), "mysql")


def _audit_columns() -> list[sa.Column]:
    return [
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "tour_eoi_submission",
        *_audit_columns(),
        sa.Column("remote_id", sa.String(length=36), nullable=False),
        sa.Column("centre_id", sa.String(length=36), nullable=False),
        sa.Column("form_id", sa.String(length=36), nullable=False),
        sa.Column("external_reference_id", sa.String(length=64), nullable=False),
        sa.Column("initials", sa.String(length=16), nullable=False),
        sa.Column("access_active", sa.Boolean(), nullable=False),
        sa.Column("availability", sa.String(length=16), nullable=True),
        sa.Column("unavailable_dates", sa.JSON(), nullable=True),
        sa.Column("remote_submitted_at", _instant(), nullable=False),
        sa.Column("remote_updated_at", _instant(), nullable=False),
        sa.Column("legacy_sevadar_id", sa.Integer(), nullable=True),
        sa.Column("sevadar_id", sa.String(length=36), nullable=True),
        sa.Column("match_status", sa.String(length=24), nullable=False),
        sa.Column("answers", sa.JSON(), nullable=True),
        sa.ForeignKeyConstraint(["centre_id"], ["centre.id"], name="fk_tour_eoi_submission_centre"),
        sa.ForeignKeyConstraint(
            ["sevadar_id"],
            ["sevadar.id"],
            name="fk_tour_eoi_submission_sevadar",
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            "match_status IN ('MATCHED', 'CHECK_INITIALS', 'NOT_FOUND', 'AMBIGUOUS', "
            "'INVALID_REFERENCE')",
            name="ck_tour_eoi_submission_match_status",
        ),
        sa.CheckConstraint(
            "availability IS NULL OR availability IN ('yes', 'partial', 'no')",
            name="ck_tour_eoi_submission_availability",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("remote_id", name="uq_tour_eoi_submission_remote_id"),
    )
    op.create_index(
        "ix_tour_eoi_submission_centre_id", "tour_eoi_submission", ["centre_id"], unique=False
    )
    op.create_index(
        "ix_tour_eoi_submission_legacy_sevadar_id",
        "tour_eoi_submission",
        ["legacy_sevadar_id"],
        unique=False,
    )
    op.create_index(
        "ix_tour_eoi_submission_sevadar_id", "tour_eoi_submission", ["sevadar_id"], unique=False
    )

    op.create_table(
        "tour_eoi_question",
        *_audit_columns(),
        sa.Column("remote_id", sa.String(length=36), nullable=False),
        sa.Column("centre_id", sa.String(length=36), nullable=False),
        sa.Column("form_id", sa.String(length=36), nullable=False),
        sa.Column("prompt", sa.String(length=500), nullable=False),
        sa.Column("question_type", sa.String(length=24), nullable=False),
        sa.Column("options", sa.JSON(), nullable=False),
        sa.Column("position", sa.Integer(), server_default="0", nullable=False),
        sa.Column("active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.ForeignKeyConstraint(["centre_id"], ["centre.id"], name="fk_tour_eoi_question_centre"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("remote_id", name="uq_tour_eoi_question_remote_id"),
    )
    op.create_index(
        "ix_tour_eoi_question_centre_id", "tour_eoi_question", ["centre_id"], unique=False
    )

    op.create_table(
        "tour_eoi_sync_run",
        *_audit_columns(),
        sa.Column("trigger", sa.String(length=16), nullable=False),
        sa.Column("triggered_by", sa.String(length=36), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("started_at", _instant(), nullable=False),
        sa.Column("finished_at", _instant(), nullable=True),
        sa.Column("fetched", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created", sa.Integer(), server_default="0", nullable=False),
        sa.Column("updated", sa.Integer(), server_default="0", nullable=False),
        sa.Column("removed", sa.Integer(), server_default="0", nullable=False),
        sa.Column("warning", sa.String(length=255), nullable=True),
        sa.Column("error", sa.String(length=500), nullable=True),
        sa.CheckConstraint("status IN ('SUCCEEDED', 'FAILED')", name="ck_tour_eoi_sync_run_status"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_tour_eoi_sync_run_status_started",
        "tour_eoi_sync_run",
        ["status", "started_at"],
        unique=False,
    )

    seed_permissions(op.get_bind(), TOUR_EOI_PERMISSIONS)


def downgrade() -> None:
    bind = op.get_bind()
    permission_ids = [permission_id(code) for code in TOUR_EOI_PERMISSIONS]
    bind.execute(
        RolePermission.__table__.delete().where(
            RolePermission.__table__.c.permission_id.in_(permission_ids)
        )
    )
    bind.execute(Permission.__table__.delete().where(Permission.__table__.c.id.in_(permission_ids)))

    # Dropping a table drops its indexes. Dropping an index that backs a
    # foreign key first fails on MySQL (error 1553), so none is dropped alone.
    op.drop_table("tour_eoi_sync_run")
    op.drop_table("tour_eoi_question")
    op.drop_table("tour_eoi_submission")
