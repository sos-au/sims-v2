"""Seed the attendance.* permissions + their role-permission links.

seed_rbac (0007) is a plain insert, so re-running it would collide on existing
rows. This migration inserts ONLY the new attendance permissions and links them
to roles per ROLE_PERMISSIONS (the dev bypass user already gets them via
ALL_PERMISSIONS at import time; this is for real DB-backed users).

Revision ID: 0012_attendance_permissions
Revises: 0011_sevadar_attendance
Create Date: 2026-06-08
"""

from alembic import op

from app.models.role_enum import (
    PERMISSIONS,
    permission_id,
    permission_module,
)
from app.models.user import Permission, RolePermission
from app.services.auth import seed_permissions

revision = "0012_attendance_permissions"
down_revision = "0011_sevadar_attendance"
branch_labels = None
depends_on = None

ATTENDANCE_PERMS = [c for c in PERMISSIONS if permission_module(c) == "attendance"]


def upgrade() -> None:
    seed_permissions(op.get_bind(), ATTENDANCE_PERMS)


def downgrade() -> None:
    bind = op.get_bind()
    pids = [permission_id(code) for code in ATTENDANCE_PERMS]
    bind.execute(
        RolePermission.__table__.delete().where(
            RolePermission.__table__.c.permission_id.in_(pids)
        )
    )
    bind.execute(Permission.__table__.delete().where(Permission.__table__.c.id.in_(pids)))
