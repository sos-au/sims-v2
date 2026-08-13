"""Allow coordinators to read events used by seva workflows.

Revision ID: 0095_coordinator_event_read
Revises: 0094_sangat_attendance_drop_event
"""

from __future__ import annotations

from alembic import op

from app.models.role_enum import Role, permission_id, role_id
from app.models.user import RolePermission
from app.services.auth import seed_permissions

revision = "0095_coordinator_event_read"
down_revision = "0094_sangat_attendance_drop_event"
branch_labels = None
depends_on = None


def upgrade() -> None:
    seed_permissions(op.get_bind(), ["event.read"])


def downgrade() -> None:
    op.get_bind().execute(
        RolePermission.__table__.delete().where(
            RolePermission.__table__.c.role_id == role_id(Role.COORDINATOR),
            RolePermission.__table__.c.permission_id == permission_id("event.read"),
        )
    )
