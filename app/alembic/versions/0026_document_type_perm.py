"""Seed the document_type.manage permission + its role-permission links.

Mirrors 0021_audit_permission: seed_rbac (0007) is a plain insert, so this
inserts only the new permission and links it to roles per ROLE_PERMISSIONS.

Revision ID: 0026_document_type_perm
Revises: 0025_sevadar_documents
Create Date: 2026-07-13
"""

from alembic import op

from app.models.role_enum import (
    PERMISSIONS,
    permission_id,
    permission_module,
)
from app.models.user import Permission, RolePermission
from app.services.auth import seed_permissions

revision = "0026_document_type_perm"
down_revision = "0025_sevadar_documents"
branch_labels = None
depends_on = None

DOC_TYPE_PERMS = [c for c in PERMISSIONS if permission_module(c) == "document_type"]


def upgrade() -> None:
    seed_permissions(op.get_bind(), DOC_TYPE_PERMS)


def downgrade() -> None:
    bind = op.get_bind()
    pids = [permission_id(code) for code in DOC_TYPE_PERMS]
    bind.execute(
        RolePermission.__table__.delete().where(
            RolePermission.__table__.c.permission_id.in_(pids)
        )
    )
    bind.execute(Permission.__table__.delete().where(Permission.__table__.c.id.in_(pids)))
