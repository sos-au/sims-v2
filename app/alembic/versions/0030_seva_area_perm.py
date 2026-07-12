"""Seed the seva_area.manage permission + its role-permission links.

Mirrors 0028_certificate_type_perm. Unlike document_type.manage /
certificate_type.manage, this is NOT granted to CENTRE_ADMIN — seva areas
are a shared, org-wide taxonomy (not centre-scoped), so only NATIONAL_ADMIN
(via ALL_PERMISSIONS) gets it.

Revision ID: 0030_seva_area_perm
Revises: 0029_types_per_centre
Create Date: 2026-07-13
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

revision = "0030_seva_area_perm"
down_revision = "0029_types_per_centre"
branch_labels = None
depends_on = None

SEVA_AREA_PERMS = [c for c in PERMISSIONS if permission_module(c) == "seva_area"]


def upgrade() -> None:
    bind = op.get_bind()
    now = datetime.utcnow()
    bind.execute(
        Permission.__table__.insert(),
        [
            {
                "id": permission_id(code),
                "code": code,
                "module": "seva_area",
                "description": PERMISSIONS[code],
                "created_by": None,
                "created_at": now,
                "updated_by": None,
                "updated_at": now,
            }
            for code in SEVA_AREA_PERMS
        ],
    )
    links = [
        {"role_id": role_id(role), "permission_id": permission_id(code)}
        for role in ROLE_META
        for code in SEVA_AREA_PERMS
        if code in ROLE_PERMISSIONS[role]
    ]
    if links:
        bind.execute(RolePermission.__table__.insert(), links)


def downgrade() -> None:
    bind = op.get_bind()
    pids = [permission_id(code) for code in SEVA_AREA_PERMS]
    bind.execute(
        RolePermission.__table__.delete().where(
            RolePermission.__table__.c.permission_id.in_(pids)
        )
    )
    bind.execute(Permission.__table__.delete().where(Permission.__table__.c.id.in_(pids)))
