"""Seed the sangat_attendance.* permissions + their role-permission links.

Mirrors 0012_attendance_permissions: seed_rbac (0007) is a plain insert, so
this inserts only the new permissions and links them to roles per
ROLE_PERMISSIONS.

Revision ID: 0019_sangat_attendance_perms
Revises: 0018_sangat_attendance
Create Date: 2026-07-05
"""

from alembic import op

from app.models.role_enum import (
    PERMISSIONS,
    permission_id,
    permission_module,
)
from app.models.user import Permission, RolePermission
from app.services.auth import seed_permissions

revision = "0019_sangat_attendance_perms"
down_revision = "0018_sangat_attendance"
branch_labels = None
depends_on = None

SANGAT_ATTENDANCE_PERMS = [c for c in PERMISSIONS if permission_module(c) == "sangat_attendance"]


def upgrade() -> None:
    seed_permissions(op.get_bind(), SANGAT_ATTENDANCE_PERMS)


def downgrade() -> None:
    bind = op.get_bind()
    pids = [permission_id(code) for code in SANGAT_ATTENDANCE_PERMS]
    bind.execute(
        RolePermission.__table__.delete().where(
            RolePermission.__table__.c.permission_id.in_(pids)
        )
    )
    bind.execute(Permission.__table__.delete().where(Permission.__table__.c.id.in_(pids)))
