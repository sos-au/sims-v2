"""Seed ID-card template configuration permissions.

Revision ID: 0088_id_card_template_permissions
Revises: 0087_id_card_templates
"""

from __future__ import annotations

from alembic import op

from app.models.role_enum import permission_id
from app.models.user import Permission, RolePermission
from app.services.auth import seed_permissions

revision = "0088_id_card_template_permissions"
down_revision = "0087_id_card_templates"
branch_labels = None
depends_on = None


TEMPLATE_PERMISSIONS = ["id_cards.template.write", "id_cards.template.approve"]


def upgrade() -> None:
    seed_permissions(op.get_bind(), TEMPLATE_PERMISSIONS)


def downgrade() -> None:
    bind = op.get_bind()
    permission_ids = [permission_id(code) for code in TEMPLATE_PERMISSIONS]
    bind.execute(
        RolePermission.__table__.delete().where(
            RolePermission.__table__.c.permission_id.in_(permission_ids)
        )
    )
    bind.execute(Permission.__table__.delete().where(Permission.__table__.c.id.in_(permission_ids)))
