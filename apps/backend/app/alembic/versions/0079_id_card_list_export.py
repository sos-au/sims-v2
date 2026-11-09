"""ID-card register list export permission (Spec 10 EXP-06), later removed.

The export and its permission were removed by the owner on 2026-11-09, so this step
seeds nothing. Revision 0141 deletes the permission from databases that still hold it.

Revision ID: 0079_id_card_list_export
Revises: 0078_seva_assignment_list_export
"""

from __future__ import annotations

from alembic import op

from app.models.role_enum import permission_id
from app.models.user import Permission, RolePermission

revision = "0079_id_card_list_export"
down_revision = "0078_seva_assignment_list_export"
branch_labels = None
depends_on = None

REMOVED_PERMISSION = "id_cards.export"


def upgrade() -> None:
    return None


def downgrade() -> None:
    bind = op.get_bind()
    pid = permission_id(REMOVED_PERMISSION)
    bind.execute(
        RolePermission.__table__.delete().where(RolePermission.__table__.c.permission_id == pid)
    )
    bind.execute(Permission.__table__.delete().where(Permission.__table__.c.id == pid))
