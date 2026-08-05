"""Create id_card + id_card_event register tables (Plan 08 Package 2a).

Revision ID: 0066_id_card_register
Revises: 0065_compliance_report
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from app.models.role_enum import PERMISSIONS, permission_id
from app.models.user import Permission, RolePermission
from app.services.auth import seed_permissions

revision = "0066_id_card_register"
down_revision = "0065_compliance_report"
branch_labels = None
depends_on = None

C36 = sa.String(36)
ID_CARD_PERMS = [c for c in PERMISSIONS if c.startswith("id_cards.")]


def upgrade() -> None:
    op.create_table(
        "id_card",
        sa.Column("id", C36, primary_key=True),
        sa.Column("centre_id", C36, sa.ForeignKey("centre.id"), nullable=False),
        sa.Column("sevadar_id", C36, sa.ForeignKey("sevadar.id"), nullable=False),
        sa.Column("card_code", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("issued_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.Date(), nullable=True),
        sa.Column("qr_credential_id", C36, sa.ForeignKey("qr_credential.id"), nullable=True),
        sa.Column("replaced_by_id", C36, nullable=True),
        sa.Column("replaces_id", C36, nullable=True),
        sa.Column("handed_over_at", sa.DateTime(), nullable=True),
        sa.Column("handed_to", sa.String(16), nullable=True),
        sa.Column("handover_details", sa.String(255), nullable=True),
        sa.Column("comments", sa.String(2000), nullable=True),
        sa.Column("active_key", C36, nullable=True),
        sa.Column("created_by", C36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", C36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("centre_id", "card_code", name="uq_id_card_centre_code"),
        sa.UniqueConstraint("active_key", name="uq_id_card_active_key"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
    )
    op.create_index("ix_id_card_centre_id", "id_card", ["centre_id"])
    op.create_index("ix_id_card_sevadar_id", "id_card", ["sevadar_id"])
    op.create_index("ix_id_card_card_code", "id_card", ["card_code"])
    op.create_index("ix_id_card_status", "id_card", ["status"])
    op.create_index("ix_id_card_issued_at", "id_card", ["issued_at"])
    op.create_index("ix_id_card_expires_at", "id_card", ["expires_at"])

    op.create_table(
        "id_card_event",
        sa.Column("id", C36, primary_key=True),
        sa.Column("id_card_id", C36, sa.ForeignKey("id_card.id"), nullable=False),
        sa.Column("centre_id", C36, sa.ForeignKey("centre.id"), nullable=False),
        sa.Column("batch_id", C36, nullable=True),
        sa.Column("event_type", sa.String(32), nullable=False),
        sa.Column("actor_user_id", C36, nullable=True),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("occurred_at", sa.DateTime(), nullable=False),
        sa.Column("evidence_ref", sa.String(255), nullable=True),
        sa.Column("created_by", C36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", C36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
    )
    op.create_index("ix_id_card_event_id_card_id", "id_card_event", ["id_card_id"])
    op.create_index("ix_id_card_event_centre_id", "id_card_event", ["centre_id"])
    op.create_index("ix_id_card_event_event_type", "id_card_event", ["event_type"])
    op.create_index("ix_id_card_event_occurred_at", "id_card_event", ["occurred_at"])

    seed_permissions(op.get_bind(), ID_CARD_PERMS)


def downgrade() -> None:
    bind = op.get_bind()
    pids = [permission_id(code) for code in ID_CARD_PERMS]
    bind.execute(
        RolePermission.__table__.delete().where(RolePermission.__table__.c.permission_id.in_(pids))
    )
    bind.execute(Permission.__table__.delete().where(Permission.__table__.c.id.in_(pids)))
    op.drop_table("id_card_event")
    op.drop_table("id_card")
