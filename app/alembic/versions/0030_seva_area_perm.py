"""Seed the seva_area.manage permission + its role-permission links.

Mirrors 0028_certificate_type_perm. Unlike document_type.manage /
certificate_type.manage, this is NOT granted to CENTRE_ADMIN — seva areas
are a shared, org-wide taxonomy (not centre-scoped), so only NATIONAL_ADMIN
(via ALL_PERMISSIONS) gets it.

Revision ID: 0030_seva_area_perm
Revises: 0029_types_per_centre
Create Date: 2026-07-13
"""

from alembic import op

from app.models.role_enum import PERMISSIONS, permission_id, permission_module
from app.models.user import Permission, RolePermission
from app.services.auth import seed_permissions

revision = "0030_seva_area_perm"
down_revision = "0029_types_per_centre"
branch_labels = None
depends_on = None

SEVA_AREA_PERMS = [c for c in PERMISSIONS if permission_module(c) == "seva_area"]


def upgrade() -> None:
    # Idempotent insert-if-missing (consistent with the other perm seeders and
    # dialect-agnostic — runs identically on SQLite and MySQL).
    seed_permissions(op.get_bind(), SEVA_AREA_PERMS)


def downgrade() -> None:
    bind = op.get_bind()
    pids = [permission_id(code) for code in SEVA_AREA_PERMS]
    bind.execute(
        RolePermission.__table__.delete().where(
            RolePermission.__table__.c.permission_id.in_(pids)
        )
    )
    bind.execute(Permission.__table__.delete().where(Permission.__table__.c.id.in_(pids)))
