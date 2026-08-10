"""Add auditable ID-card placeholder photo approvals.

Revision ID: 0091_id_card_placeholder_photos
Revises: 0090_permanent_id_cards
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from app.models.role_enum import permission_id
from app.models.user import Permission, RolePermission
from app.services.auth import seed_permissions

revision = "0091_id_card_placeholder_photos"
down_revision = "0090_permanent_id_cards"
branch_labels = None
depends_on = None

PERMISSIONS = ["id_cards.placeholder_photo.approve"]


def upgrade() -> None:
    seed_permissions(op.get_bind(), PERMISSIONS)
    with op.batch_alter_table("id_card_batch_item") as batch_op:
        batch_op.add_column(
            sa.Column("photo_source", sa.String(length=32), nullable=False, server_default="PHOTO")
        )
    with op.batch_alter_table("id_card_batch_item") as batch_op:
        batch_op.alter_column("photo_source", server_default=None)


def downgrade() -> None:
    with op.batch_alter_table("id_card_batch_item") as batch_op:
        batch_op.drop_column("photo_source")
    bind = op.get_bind()
    permission_ids = [permission_id(code) for code in PERMISSIONS]
    bind.execute(
        RolePermission.__table__.delete().where(
            RolePermission.__table__.c.permission_id.in_(permission_ids)
        )
    )
    bind.execute(Permission.__table__.delete().where(Permission.__table__.c.id.in_(permission_ids)))
