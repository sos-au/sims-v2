"""Add spreadsheet-based phone-tree campaigns.

Revision ID: 0139_phone_tree
Revises: 0138_tour_eoi_mirror
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from app.models.role_enum import permission_id
from app.models.user import Permission, RolePermission
from app.services.auth import seed_permissions

revision = "0139_phone_tree"
down_revision = "0138_tour_eoi_mirror"
branch_labels = None
depends_on = None

PHONE_TREE_PERMISSIONS = [
    "phone_tree.read",
    "phone_tree.write",
    "phone_tree.export",
    "phone_tree.import",
]


def _audit_columns() -> list[sa.Column]:
    return [
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    ]


def upgrade() -> None:
    seed_permissions(op.get_bind(), PHONE_TREE_PERMISSIONS)

    op.create_table(
        "phone_tree_campaign",
        *_audit_columns(),
        sa.Column("centre_id", sa.String(36), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("status", sa.String(16), server_default="DRAFT", nullable=False),
        sa.Column("source_filters_json", sa.Text(), server_default="{}", nullable=False),
        sa.Column("generated_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint(
            "status IN ('DRAFT','GENERATED','PARTIAL','COMPLETE','ARCHIVED')",
            name="ck_phone_tree_campaign_status",
        ),
        sa.ForeignKeyConstraint(["centre_id"], ["centre.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_phone_tree_campaign_centre_id", "phone_tree_campaign", ["centre_id"])
    op.create_index("ix_phone_tree_campaign_status", "phone_tree_campaign", ["status"])

    op.create_table(
        "phone_tree_team",
        *_audit_columns(),
        sa.Column("campaign_id", sa.String(36), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("team_leader_name", sa.String(200), nullable=False),
        sa.Column("position", sa.Integer(), server_default="0", nullable=False),
        sa.ForeignKeyConstraint(["campaign_id"], ["phone_tree_campaign.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("campaign_id", "position", name="uq_phone_tree_team_position"),
    )
    op.create_index("ix_phone_tree_team_campaign_id", "phone_tree_team", ["campaign_id"])

    op.create_table(
        "phone_tree_caller",
        *_audit_columns(),
        sa.Column("team_id", sa.String(36), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("position", sa.Integer(), server_default="0", nullable=False),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("password_ciphertext", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["team_id"], ["phone_tree_team.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("team_id", "position", name="uq_phone_tree_caller_position"),
    )
    op.create_index("ix_phone_tree_caller_team_id", "phone_tree_caller", ["team_id"])

    op.create_table(
        "phone_tree_assignment",
        *_audit_columns(),
        sa.Column("campaign_id", sa.String(36), nullable=False),
        sa.Column("team_id", sa.String(36), nullable=False),
        sa.Column("caller_id", sa.String(36), nullable=False),
        sa.Column("sangat_id", sa.String(36), nullable=False),
        sa.Column("list_order", sa.Integer(), nullable=False),
        sa.Column("first_name", sa.String(100), nullable=True),
        sa.Column("last_name", sa.String(255), nullable=True),
        sa.Column("mobile", sa.String(20), nullable=True),
        sa.Column("suburb", sa.String(100), nullable=True),
        sa.Column("phone_call_status", sa.String(120), nullable=True),
        sa.Column("management_response_required", sa.Boolean(), nullable=True),
        sa.Column("language_callback_required", sa.Boolean(), nullable=True),
        sa.Column("additional_comments", sa.Text(), nullable=True),
        sa.Column("imported_at", sa.DateTime(), nullable=True),
        sa.Column("imported_filename", sa.String(255), nullable=True),
        sa.ForeignKeyConstraint(["campaign_id"], ["phone_tree_campaign.id"]),
        sa.ForeignKeyConstraint(["team_id"], ["phone_tree_team.id"]),
        sa.ForeignKeyConstraint(["caller_id"], ["phone_tree_caller.id"]),
        sa.ForeignKeyConstraint(["sangat_id"], ["sangat.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("campaign_id", "sangat_id", name="uq_phone_tree_campaign_sangat"),
        sa.UniqueConstraint("caller_id", "list_order", name="uq_phone_tree_caller_order"),
    )
    for column in ("campaign_id", "team_id", "caller_id", "sangat_id", "phone_call_status"):
        op.create_index(f"ix_phone_tree_assignment_{column}", "phone_tree_assignment", [column])

    op.create_table(
        "phone_tree_upload",
        *_audit_columns(),
        sa.Column("campaign_id", sa.String(36), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("imported_rows", sa.Integer(), server_default="0", nullable=False),
        sa.Column("rejected_rows", sa.Integer(), server_default="0", nullable=False),
        sa.Column("uploaded_at", sa.DateTime(), nullable=False),
        sa.Column("uploaded_by_user_id", sa.String(36), nullable=False),
        sa.ForeignKeyConstraint(["campaign_id"], ["phone_tree_campaign.id"]),
        sa.ForeignKeyConstraint(["uploaded_by_user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_phone_tree_upload_campaign_id", "phone_tree_upload", ["campaign_id"])
    op.create_index("ix_phone_tree_upload_content_hash", "phone_tree_upload", ["content_hash"])


def downgrade() -> None:
    op.drop_table("phone_tree_upload")
    op.drop_table("phone_tree_assignment")
    op.drop_table("phone_tree_caller")
    op.drop_table("phone_tree_team")
    op.drop_table("phone_tree_campaign")

    bind = op.get_bind()
    permission_ids = [permission_id(code) for code in PHONE_TREE_PERMISSIONS]
    bind.execute(
        RolePermission.__table__.delete().where(
            RolePermission.__table__.c.permission_id.in_(permission_ids)
        )
    )
    bind.execute(Permission.__table__.delete().where(Permission.__table__.c.id.in_(permission_ids)))
