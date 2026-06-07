"""Seed the attendance.* permissions + their role-permission links.

seed_rbac (0007) is a plain insert, so re-running it would collide on existing
rows. This migration inserts ONLY the new attendance permissions and links them
to roles per ROLE_PERMISSIONS (the dev bypass user already gets them via
ALL_PERMISSIONS at import time; this is for real DB-backed users).

Revision ID: 0012_attendance_permissions
Revises: 0011_sevadar_attendance
Create Date: 2026-06-08
"""

from datetime import datetime

from alembic import op

from app.models.role_enum import (
    PERMISSIONS,
    ROLE_META,
    ROLE_PERMISSIONS,
    permission_id,
    permission_module,
    role_id,
)
from app.models.user import Permission, RolePermission

revision = "0012_attendance_permissions"
down_revision = "0011_sevadar_attendance"
branch_labels = None
depends_on = None

ATTENDANCE_PERMS = [c for c in PERMISSIONS if permission_module(c) == "attendance"]


def upgrade() -> None:
    bind = op.get_bind()
    now = datetime.utcnow()
    bind.execute(
        Permission.__table__.insert(),
        [
            {
                "id": permission_id(code),
                "code": code,
                "module": "attendance",
                "description": PERMISSIONS[code],
                "created_by": None,
                "created_at": now,
                "updated_by": None,
                "updated_at": now,
            }
            for code in ATTENDANCE_PERMS
        ],
    )
    links = [
        {"role_id": role_id(role), "permission_id": permission_id(code)}
        for role in ROLE_META
        for code in ATTENDANCE_PERMS
        if code in ROLE_PERMISSIONS[role]
    ]
    if links:
        bind.execute(RolePermission.__table__.insert(), links)


def downgrade() -> None:
    bind = op.get_bind()
    pids = [permission_id(code) for code in ATTENDANCE_PERMS]
    bind.execute(
        RolePermission.__table__.delete().where(
            RolePermission.__table__.c.permission_id.in_(pids)
        )
    )
    bind.execute(Permission.__table__.delete().where(Permission.__table__.c.id.in_(pids)))
