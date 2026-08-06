"""Seed seva assignment list export permission (Spec 10 EXP-05).

Revision ID: 0078_seva_assignment_list_export
Revises: 0077_waitlist_list_export
"""

from __future__ import annotations

from alembic import op

from app.models.role_enum import PERMISSIONS, permission_id
from app.models.user import Permission, RolePermission
from app.services.auth import seed_permissions

revision = "0078_seva_assignment_list_export"
down_revision = "0077_waitlist_list_export"
branch_labels = None
depends_on = None

SEVA_EXPORT_PERMS = [c for c in PERMISSIONS if c == "seva.export"]


def upgrade() -> None:
    seed_permissions(op.get_bind(), SEVA_EXPORT_PERMS)


def downgrade() -> None:
    bind = op.get_bind()
    pids = [permission_id(code) for code in SEVA_EXPORT_PERMS]
    bind.execute(
        RolePermission.__table__.delete().where(RolePermission.__table__.c.permission_id.in_(pids))
    )
    bind.execute(Permission.__table__.delete().where(Permission.__table__.c.id.in_(pids)))
