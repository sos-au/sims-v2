"""Seed the certificate_type.manage permission + its role-permission links.

Mirrors 0026_document_type_perm: seed_rbac (0007) is a plain insert, so this
inserts only the new permission and links it to roles per ROLE_PERMISSIONS.

Revision ID: 0028_certificate_type_perm
Revises: 0027_certificate_type_active
Create Date: 2026-07-12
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

revision = "0028_certificate_type_perm"
down_revision = "0027_certificate_type_active"
branch_labels = None
depends_on = None

CERT_TYPE_PERMS = [c for c in PERMISSIONS if permission_module(c) == "certificate_type"]


def upgrade() -> None:
    bind = op.get_bind()
    now = datetime.utcnow()
    bind.execute(
        Permission.__table__.insert(),
        [
            {
                "id": permission_id(code),
                "code": code,
                "module": "certificate_type",
                "description": PERMISSIONS[code],
                "created_by": None,
                "created_at": now,
                "updated_by": None,
                "updated_at": now,
            }
            for code in CERT_TYPE_PERMS
        ],
    )
    links = [
        {"role_id": role_id(role), "permission_id": permission_id(code)}
        for role in ROLE_META
        for code in CERT_TYPE_PERMS
        if code in ROLE_PERMISSIONS[role]
    ]
    if links:
        bind.execute(RolePermission.__table__.insert(), links)


def downgrade() -> None:
    bind = op.get_bind()
    pids = [permission_id(code) for code in CERT_TYPE_PERMS]
    bind.execute(
        RolePermission.__table__.delete().where(
            RolePermission.__table__.c.permission_id.in_(pids)
        )
    )
    bind.execute(Permission.__table__.delete().where(Permission.__table__.c.id.in_(pids)))
