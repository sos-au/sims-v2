"""Seed check-in policy permission.

Revision ID: 0086_check_in_policy_permission
Revises: 0085_check_in_rules
"""

from alembic import op

from app.models.role_enum import permission_id
from app.models.user import Permission, RolePermission
from app.services.auth import seed_permissions

revision = "0086_check_in_policy_permission"
down_revision = "0085_check_in_rules"
branch_labels = None
depends_on = None


def upgrade() -> None:
    seed_permissions(op.get_bind(), ["check_in_policy.manage"])


def downgrade() -> None:
    bind = op.get_bind()
    permission = permission_id("check_in_policy.manage")
    bind.execute(
        RolePermission.__table__.delete().where(
            RolePermission.__table__.c.permission_id == permission
        )
    )
    bind.execute(Permission.__table__.delete().where(Permission.__table__.c.id == permission))
