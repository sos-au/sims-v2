"""Seed the suburb.manage permission and centre-admin role links."""

from __future__ import annotations

from alembic import op

from app.models.role_enum import permission_id
from app.models.user import Permission, RolePermission
from app.services.auth import seed_permissions

revision = "0132_suburb_manage_permission"
down_revision = "0131_canonical_centre_codes"
branch_labels = None
depends_on = None

SUBURB_PERMISSIONS = ["suburb.manage"]


def upgrade() -> None:
    seed_permissions(op.get_bind(), SUBURB_PERMISSIONS)


def downgrade() -> None:
    bind = op.get_bind()
    permission_ids = [permission_id(code) for code in SUBURB_PERMISSIONS]
    bind.execute(
        RolePermission.__table__.delete().where(
            RolePermission.__table__.c.permission_id.in_(permission_ids)
        )
    )
    bind.execute(Permission.__table__.delete().where(Permission.__table__.c.id.in_(permission_ids)))
