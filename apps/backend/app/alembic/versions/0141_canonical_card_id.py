"""Canonical card ID: split card permissions and add sevadar.card_id.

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
BATCH_SIZE = 500
CARD_ID_INDEX = "ix_sevadar_card_id"
V1_UNKNOWN_STATE_PREFIX = "99"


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


def _sevadar_batch(bind: sa.Connection, after_id: str) -> list[sa.Row]:
    return list(
        bind.execute(
            sa.text(
                "SELECT s.id, s.simsv1_card_id, p.first_name, p.last_name, ("
                "SELECT a.external_id FROM external_identifier_alias a "
                "WHERE a.entity_type = 'sevadar' AND a.entity_uuid = s.id "
                "AND a.identifier_type IN ('HUMAN_REF', 'human_ref') "
                "AND a.valid_to IS NULL LIMIT 1) AS human_ref "
                "FROM sevadar s JOIN sangat p ON p.id = s.sangat_id "
                "WHERE s.id > :after ORDER BY s.id LIMIT :limit"
            ),
            {"after": after_id, "limit": BATCH_SIZE},
        )
    )


def _card_codes(bind: sa.Connection, sevadar_ids: list[str]) -> dict[str, set[str]]:
    statement = sa.text(
        "SELECT sevadar_id, card_code FROM id_card WHERE sevadar_id IN :ids"
    ).bindparams(sa.bindparam("ids", expanding=True))
    codes: dict[str, set[str]] = {}
    for sevadar_id, code in bind.execute(statement, {"ids": sevadar_ids}):
        codes.setdefault(sevadar_id, set()).add(code)
    return codes


def _who(row: sa.Row) -> str:
    name = f"{row.first_name or ''} {row.last_name or ''}".strip()
    reference = f", reference {row.human_ref}" if row.human_ref else ""
    return f"{name!r} (internal ID {row.id}{reference})"


def _candidate(row: sa.Row, codes: set[str]) -> str | None:
    if row.simsv1_card_id:
        if codes and codes != {row.simsv1_card_id}:
            logger.warning(
                "Sevadar %s: ID card rows hold %s; the SIMS v1 card ID %s is used",
                _who(row),
                sorted(codes),
                row.simsv1_card_id,
            )
        return str(row.simsv1_card_id)
    if len(codes) == 1:
        return next(iter(codes))
    if len(codes) > 1:
        logger.warning(
            "Sevadar %s: ID card rows hold different codes %s; card ID left empty",
            _who(row),
            sorted(codes),
        )
    return None


def _collect_candidates(bind: sa.Connection) -> dict[str, tuple[str, str]]:
    """Return sevadar id -> (card ID, description) for every sevadar with a candidate."""
    found: dict[str, tuple[str, str]] = {}
    after_id = ""
    while True:
        rows = _sevadar_batch(bind, after_id)
        if not rows:
            return found
        codes = _card_codes(bind, [row.id for row in rows])
        for row in rows:
            value = _candidate(row, codes.get(row.id, set()))
            if value is not None:
                found[row.id] = (value, _who(row))
        after_id = rows[-1].id


def _fillable(found: dict[str, tuple[str, str]]) -> dict[str, str]:
    owners: dict[str, list[str]] = {}
    for sevadar_id, (value, _) in found.items():
        owners.setdefault(value, []).append(sevadar_id)
    fill: dict[str, str] = {}
    for value, ids in owners.items():
        if value.startswith(V1_UNKNOWN_STATE_PREFIX):
            for sevadar_id in ids:
                logger.warning(
                    "Sevadar %s: card ID %s starts with 99; card ID left empty",
                    found[sevadar_id][1],
                    value,
                )
        elif len(ids) > 1:
            for sevadar_id in ids:
                logger.warning(
                    "Sevadar %s: card ID %s is shared by %d sevadars; card ID left empty",
                    found[sevadar_id][1],
                    value,
                    len(ids),
                )
        else:
            fill[ids[0]] = value
    return fill


def _fill_card_ids(bind: sa.Connection) -> None:
    fill = _fillable(_collect_candidates(bind))
    items = sorted(fill.items())
    for start in range(0, len(items), BATCH_SIZE):
        bind.execute(
            sa.text("UPDATE sevadar SET card_id = :card_id WHERE id = :id"),
            [{"id": i, "card_id": v} for i, v in items[start : start + BATCH_SIZE]],
        )


def upgrade() -> None:
    bind = op.get_bind()
    op.add_column("sevadar", sa.Column("card_id", sa.String(length=32), nullable=True))
    _fill_card_ids(bind)
    op.create_index(CARD_ID_INDEX, "sevadar", ["card_id"], unique=True)
    seed_permissions(bind, NEW_PERMISSIONS)
    _copy_grants(bind, "id_cards.write", PRINT_CODES)
    _copy_grants(bind, REMOVED_PERMISSION, ["qr_credential.reset"])
    _log_roles_losing_qr_access(bind)
    _delete_permissions(bind, [REMOVED_PERMISSION])
    for code in OLD_DESCRIPTIONS:
        _set_description(bind, code, PERMISSIONS[code])


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        # SQLite cannot drop an indexed column; MySQL drops the index with the column.
        bind.execute(sa.text(f"DROP INDEX {CARD_ID_INDEX}"))
    op.drop_column("sevadar", "card_id")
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
