"""Seed the audit.read permission + its role-permission links.

Mirrors 0019_sangat_attendance_perms: seed_rbac (0007) is a plain insert, so
this inserts only the new permission and links it to roles per
ROLE_PERMISSIONS.

Revision ID: 0021_audit_permission
Revises: 0020_audit_log
Create Date: 2026-07-09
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

revision = "0021_audit_permission"
down_revision = "0020_audit_log"
branch_labels = None
depends_on = None

AUDIT_PERMS = [c for c in PERMISSIONS if permission_module(c) == "audit"]


def upgrade() -> None:
    bind = op.get_bind()
    now = datetime.utcnow()
    bind.execute(
        Permission.__table__.insert(),
        [
            {
                "id": permission_id(code),
                "code": code,
                "module": "audit",
                "description": PERMISSIONS[code],
                "created_by": None,
                "created_at": now,
                "updated_by": None,
                "updated_at": now,
            }
            for code in AUDIT_PERMS
        ],
    )
    links = [
        {"role_id": role_id(role), "permission_id": permission_id(code)}
        for role in ROLE_META
        for code in AUDIT_PERMS
        if code in ROLE_PERMISSIONS[role]
    ]
    if links:
        bind.execute(RolePermission.__table__.insert(), links)


def downgrade() -> None:
    bind = op.get_bind()
    pids = [permission_id(code) for code in AUDIT_PERMS]
    bind.execute(
        RolePermission.__table__.delete().where(
            RolePermission.__table__.c.permission_id.in_(pids)
        )
    )
    bind.execute(Permission.__table__.delete().where(Permission.__table__.c.id.in_(pids)))
