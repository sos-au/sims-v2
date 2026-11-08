"""Canonical card ID: split card print and QR reset permissions.

Revision ID: 0141_canonical_card_id
Revises: 0140_comms_management
"""

from __future__ import annotations

import logging

import sqlalchemy as sa
from alembic import op

from app.core.time import utc_now
from app.models.role_enum import PERMISSIONS, permission_id
from app.services.auth import seed_permissions

revision = "0141_canonical_card_id"
down_revision = "0140_comms_management"
branch_labels = None
depends_on = None

logger = logging.getLogger("alembic.0141")

NEW_PERMISSIONS = ["id_cards.print.pdf", "id_cards.print.badgy", "qr_credential.reset"]
REMOVED_PERMISSION = "qr_credential.write"
REMOVED_DESCRIPTION = "Issue, replace and revoke QR credentials"
PRINT_CODES = ["id_cards.print.pdf", "id_cards.print.badgy"]
OLD_DESCRIPTIONS = {
    "id_cards.write": "Issue and update physical ID cards (distribution/handover)",
    "id_cards.placeholder_photo.approve": (
        "Approve gender-based placeholder photos for ID-card output"
    ),
    "id_cards.revoke": "Revoke, void or replace physical ID cards",
}
LOG_LIMIT = 1000


def _copy_grants(bind: sa.Connection, from_code: str, to_codes: list[str]) -> None:
    for to_code in to_codes:
        bind.execute(
            sa.text(
                "INSERT INTO role_permission (role_id, permission_id) "
                "SELECT rp.role_id, :to_id FROM role_permission rp "
                "WHERE rp.permission_id = :from_id AND NOT EXISTS ("
                "SELECT 1 FROM role_permission x "
                "WHERE x.role_id = rp.role_id AND x.permission_id = :to_id)"
            ),
            {"from_id": permission_id(from_code), "to_id": permission_id(to_code)},
        )


def _log_roles_losing_qr_access(bind: sa.Connection) -> None:
    names = bind.execute(
        sa.text(
            "SELECT DISTINCT r.name FROM role_permission rp "
            "JOIN role r ON r.id = rp.role_id "
            "WHERE rp.permission_id = :qr AND NOT EXISTS ("
            "SELECT 1 FROM role_permission s "
            "WHERE s.role_id = rp.role_id AND s.permission_id = :create) "
            "ORDER BY r.name LIMIT :limit"
        ),
        {
            "qr": permission_id(REMOVED_PERMISSION),
            "create": permission_id("sevadar.write"),
            "limit": LOG_LIMIT,
        },
    ).scalars()
    for name in names:
        logger.warning(
            "Role %r held qr_credential.write without sevadar.write; "
            "it can no longer create sevadars",
            name,
        )


def _delete_permissions(bind: sa.Connection, codes: list[str]) -> None:
    ids = [permission_id(code) for code in codes]
    for table, column in (("role_permission", "permission_id"), ("permission", "id")):
        statement = sa.text(f"DELETE FROM {table} WHERE {column} IN :ids").bindparams(
            sa.bindparam("ids", expanding=True)
        )
        bind.execute(statement, {"ids": ids})


def _set_description(bind: sa.Connection, code: str, description: str) -> None:
    bind.execute(
        sa.text("UPDATE permission SET description = :d WHERE id = :id"),
        {"d": description, "id": permission_id(code)},
    )


def upgrade() -> None:
    bind = op.get_bind()
    seed_permissions(bind, NEW_PERMISSIONS)
    _copy_grants(bind, "id_cards.write", PRINT_CODES)
    _copy_grants(bind, REMOVED_PERMISSION, ["qr_credential.reset"])
    _log_roles_losing_qr_access(bind)
    _delete_permissions(bind, [REMOVED_PERMISSION])
    for code in OLD_DESCRIPTIONS:
        _set_description(bind, code, PERMISSIONS[code])


def downgrade() -> None:
    bind = op.get_bind()
    now = utc_now()
    removed_id = permission_id(REMOVED_PERMISSION)
    bind.execute(
        sa.text(
            "INSERT INTO permission (id, code, module, description, created_at, updated_at) "
            "SELECT :id, :code, 'qr_credential', :description, :now, :now "
            "WHERE NOT EXISTS (SELECT 1 FROM permission WHERE id = :id)"
        ),
        {
            "id": removed_id,
            "code": REMOVED_PERMISSION,
            "description": REMOVED_DESCRIPTION,
            "now": now,
        },
    )
    bind.execute(
        sa.text(
            "INSERT INTO role_permission (role_id, permission_id) "
            "SELECT rp.role_id, :old_id FROM role_permission rp "
            "WHERE rp.permission_id = :reset_id AND NOT EXISTS ("
            "SELECT 1 FROM role_permission x "
            "WHERE x.role_id = rp.role_id AND x.permission_id = :old_id)"
        ),
        {"old_id": removed_id, "reset_id": permission_id("qr_credential.reset")},
    )
    _delete_permissions(bind, NEW_PERMISSIONS)
    for code, description in OLD_DESCRIPTIONS.items():
        _set_description(bind, code, description)
