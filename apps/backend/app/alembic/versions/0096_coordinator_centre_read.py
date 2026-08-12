"""Allow coordinators to list their assigned centres.

Revision ID: 0096_coordinator_centre_read
Revises: 0095_coordinator_event_read
"""

from __future__ import annotations

from alembic import op

from app.models.role_enum import Role, permission_id, role_id
from app.models.user import RolePermission
from app.services.auth import seed_permissions

revision = "0096_coordinator_centre_read"
down_revision = "0095_coordinator_event_read"
branch_labels = None
depends_on = None


def upgrade() -> None:
    seed_permissions(op.get_bind(), ["centre.read"])


def downgrade() -> None:
    op.get_bind().execute(
        RolePermission.__table__.delete().where(
            RolePermission.__table__.c.role_id == role_id(Role.COORDINATOR),
            RolePermission.__table__.c.permission_id == permission_id("centre.read"),
        )
    )
