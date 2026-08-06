"""Seed event read/write/delete permissions.

Revision ID: 0082_event_permissions
Revises: 0081_attendance_open_session_unique
"""

from alembic import op

from app.models.role_enum import PERMISSIONS, permission_module
from app.models.user import Permission, RolePermission
from app.services.auth import seed_permissions

revision = "0082_event_permissions"
down_revision = "0081_attendance_open_session_unique"
branch_labels = None
depends_on = None

EVENT_PERMS = [code for code in PERMISSIONS if permission_module(code) == "event"]


def upgrade() -> None:
    seed_permissions(op.get_bind(), EVENT_PERMS)


def downgrade() -> None:
    bind = op.get_bind()
    permission_ids = [
        row[0]
        for row in bind.execute(
            Permission.__table__.select()
            .with_only_columns(Permission.__table__.c.id)
            .where(Permission.__table__.c.code.in_(EVENT_PERMS))
        )
    ]
    if permission_ids:
        bind.execute(
            RolePermission.__table__.delete().where(
                RolePermission.__table__.c.permission_id.in_(permission_ids)
            )
        )
        bind.execute(
            Permission.__table__.delete().where(Permission.__table__.c.id.in_(permission_ids))
        )
