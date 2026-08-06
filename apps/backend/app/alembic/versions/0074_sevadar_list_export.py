"""Seed sevadar list export permission (Spec 10 EXP-01).

Revision ID: 0074_sevadar_list_export
Revises: 0073_seva_report
"""

from __future__ import annotations

from alembic import op

from app.models.role_enum import PERMISSIONS, permission_id
from app.models.user import Permission, RolePermission
from app.services.auth import seed_permissions

revision = "0074_sevadar_list_export"
down_revision = "0073_seva_report"
branch_labels = None
depends_on = None

SEVADAR_EXPORT_PERMS = [c for c in PERMISSIONS if c == "sevadar.export"]


def upgrade() -> None:
    seed_permissions(op.get_bind(), SEVADAR_EXPORT_PERMS)


def downgrade() -> None:
    bind = op.get_bind()
    pids = [permission_id(code) for code in SEVADAR_EXPORT_PERMS]
    bind.execute(
        RolePermission.__table__.delete().where(RolePermission.__table__.c.permission_id.in_(pids))
    )
    bind.execute(Permission.__table__.delete().where(Permission.__table__.c.id.in_(pids)))
