"""Seed family list export permission (Spec 10 EXP-03).

Revision ID: 0076_family_list_export
Revises: 0075_sangat_list_export
"""

from __future__ import annotations

from alembic import op

from app.models.role_enum import PERMISSIONS, permission_id
from app.models.user import Permission, RolePermission
from app.services.auth import seed_permissions

revision = "0076_family_list_export"
down_revision = "0075_sangat_list_export"
branch_labels = None
depends_on = None

FAMILY_EXPORT_PERMS = [c for c in PERMISSIONS if c == "family.export"]


def upgrade() -> None:
    seed_permissions(op.get_bind(), FAMILY_EXPORT_PERMS)


def downgrade() -> None:
    bind = op.get_bind()
    pids = [permission_id(code) for code in FAMILY_EXPORT_PERMS]
    bind.execute(
        RolePermission.__table__.delete().where(RolePermission.__table__.c.permission_id.in_(pids))
    )
    bind.execute(Permission.__table__.delete().where(Permission.__table__.c.id.in_(pids)))
