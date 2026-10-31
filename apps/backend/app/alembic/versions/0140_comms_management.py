"""Add Comms Management audiences and list entries.

Revision ID: 0140_comms_management
Revises: 0139_phone_tree
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from app.models.role_enum import permission_id
from app.models.user import Permission, RolePermission
from app.services.auth import seed_permissions

revision = "0140_comms_management"
down_revision = "0139_phone_tree"
branch_labels = None
depends_on = None

COMMS_PERMISSIONS = [
    "comms.read",
    "comms.write",
    "comms.export",
    "comms.reconciliation.export",
]


def _audit_columns() -> list[sa.Column]:
    return [
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def upgrade() -> None:
    seed_permissions(op.get_bind(), COMMS_PERMISSIONS)

    op.create_table(
        "comms_audience",
        *_audit_columns(),
        sa.Column("centre_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("purpose", sa.String(length=40), nullable=False),
        sa.Column("category_area_id", sa.String(length=36), nullable=False),
        sa.Column("team_area_id", sa.String(length=36), nullable=False),
        sa.Column("membership_mode", sa.String(length=32), nullable=False),
        sa.Column("sevadar_statuses_json", sa.Text(), nullable=False),
        sa.Column("member_statuses_json", sa.Text(), nullable=False),
        sa.Column("attendance_enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("attendance_threshold", sa.Integer(), server_default="1", nullable=False),
        sa.Column("attendance_window_months", sa.Integer(), server_default="18", nullable=False),
        sa.Column("day_rules_json", sa.Text(), nullable=False),
        sa.Column("ignored_area_ids_json", sa.Text(), nullable=False),
        sa.Column("group_size", sa.Integer(), server_default="50", nullable=False),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.CheckConstraint(
            "membership_mode IN ('ANY_SELECTED', 'ONLY_SELECTED', 'SELECTED_AND_OTHER', "
            "'ONLY_SELECTED_IN_CATEGORY')",
            name="ck_comms_audience_membership_mode",
        ),
        sa.ForeignKeyConstraint(["centre_id"], ["centre.id"]),
        sa.ForeignKeyConstraint(["category_area_id"], ["seva_area.id"]),
        sa.ForeignKeyConstraint(["team_area_id"], ["seva_area.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("centre_id", "name", name="uq_comms_audience_centre_name"),
    )
    op.create_index("ix_comms_audience_centre_id", "comms_audience", ["centre_id"])

    op.create_table(
        "comms_list_entry",
        *_audit_columns(),
        sa.Column("audience_id", sa.String(length=36), nullable=False),
        sa.Column("list_kind", sa.String(length=16), nullable=False),
        sa.Column("target_kind", sa.String(length=16), nullable=False),
        sa.Column("phone_e164", sa.String(length=16), nullable=True),
        sa.Column("sevadar_id", sa.String(length=36), nullable=True),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("removed_by", sa.String(length=36), nullable=True),
        sa.Column("active_key", sa.String(length=200), nullable=True),
        sa.CheckConstraint(
            "list_kind IN ('EXCLUDE', 'INCLUDE')", name="ck_comms_list_entry_list_kind"
        ),
        sa.CheckConstraint(
            "(target_kind = 'NUMBER' AND phone_e164 IS NOT NULL AND sevadar_id IS NULL) "
            "OR (target_kind = 'SEVADAR' AND sevadar_id IS NOT NULL AND phone_e164 IS NULL)",
            name="ck_comms_list_entry_target",
        ),
        sa.ForeignKeyConstraint(["audience_id"], ["comms_audience.id"]),
        sa.ForeignKeyConstraint(["sevadar_id"], ["sevadar.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("active_key", name="uq_comms_list_entry_active_key"),
    )
    op.create_index("ix_comms_list_entry_audience_id", "comms_list_entry", ["audience_id"])


def downgrade() -> None:
    op.drop_table("comms_list_entry")
    op.drop_table("comms_audience")

    bind = op.get_bind()
    permission_ids = [permission_id(code) for code in COMMS_PERMISSIONS]
    bind.execute(
        RolePermission.__table__.delete().where(
            RolePermission.__table__.c.permission_id.in_(permission_ids)
        )
    )
    bind.execute(Permission.__table__.delete().where(Permission.__table__.c.id.in_(permission_ids)))
