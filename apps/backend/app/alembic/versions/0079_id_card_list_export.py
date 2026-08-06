"""Seed ID-card register list export permission (Spec 10 EXP-06).

Revision ID: 0079_id_card_list_export
Revises: 0078_seva_assignment_list_export
"""

from __future__ import annotations

from alembic import op

from app.models.role_enum import PERMISSIONS, permission_id
from app.models.user import Permission, RolePermission
from app.services.auth import seed_permissions

revision = "0079_id_card_list_export"
down_revision = "0078_seva_assignment_list_export"
branch_labels = None
depends_on = None

ID_CARD_EXPORT_PERMS = [c for c in PERMISSIONS if c == "id_cards.export"]


def upgrade() -> None:
    seed_permissions(op.get_bind(), ID_CARD_EXPORT_PERMS)


def downgrade() -> None:
    bind = op.get_bind()
    pids = [permission_id(code) for code in ID_CARD_EXPORT_PERMS]
    bind.execute(
        RolePermission.__table__.delete().where(RolePermission.__table__.c.permission_id.in_(pids))
    )
    bind.execute(Permission.__table__.delete().where(Permission.__table__.c.id.in_(pids)))
