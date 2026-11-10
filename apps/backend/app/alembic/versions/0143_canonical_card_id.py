"""Canonical card ID: split card permissions and add sevadar.card_id.

The upgrade also deletes the id_cards.export permission and its role grants (the ID card
CSV export was removed). A downgrade restores the permission row but not its grants,
because no record of the holders is kept. An administrator must grant it again by hand.

Revision ID: 0143_canonical_card_id
Revises: 0142_restore_seva_triggers
"""

from __future__ import annotations

import logging
import uuid
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager

import sqlalchemy as sa
from alembic import op

from app.core.time import utc_now
from app.models.role_enum import PERMISSIONS, permission_id
from app.services.auth import seed_permissions

revision = "0143_canonical_card_id"
down_revision = "0142_restore_seva_triggers"
branch_labels = None
depends_on = None

logger = logging.getLogger("alembic.0143")

NEW_PERMISSIONS = ["id_cards.print.pdf", "id_cards.print.badgy", "qr_credential.reset"]
REMOVED_PERMISSION = "qr_credential.write"
REMOVED_DESCRIPTION = "Issue, replace and revoke QR credentials"
EXPORT_PERMISSION = "id_cards.export"
EXPORT_DESCRIPTION = "Export the physical ID-card register CSV"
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
SIMSV1_CARD_INDEX = "ix_sevadar_simsv1_card_id"
CARD_CODE_INDEX = "ix_id_card_card_code"
CARD_CODE_UNIQUE = "uq_id_card_centre_code"
REMOVED_ALIAS_TYPES = ("CARD_NUMBER", "CARD_CODE_DIGEST", "CARD_CODE")
DRAFT_CARD_NAMESPACE = uuid.UUID("5b0f3c52-8a44-4d0e-9a6b-0141c0de1d01")
QR_TABLE = "qr_credential"
QR_VALUE_NAMES = {
    "upgrade": ("token_digest", "ix_qr_credential_token_digest", "uq_qr_credential_centre_digest"),
    "downgrade": ("id_qr_code", "ix_qr_credential_id_qr_code", "uq_qr_credential_centre_code"),
}
EVENT_TRIGGERS = (
    ("trg_id_card_event_no_update", "UPDATE"),
    ("trg_id_card_event_no_delete", "DELETE"),
)
EVENT_TABLE = "id_card_event"
# A card comment of up to 2000 characters is stored as the event reason.
EVENT_REASON_LENGTH = {"upgrade": 2000, "downgrade": 500}
# Downgrade only: the code before 0143 cannot read these values, so a kept row gets
# the nearest older one.
NEW_CARD_STATUSES = ("CANCELLED", "LOST", "DAMAGED_RETURNED", "REPLACED")
OLD_EVENT_FOR_NEW = {
    "REPRINTED": "MARKED_PRINTED",
    "QR_RESET": "COMMENT",
    "QR_RESET_UNDONE": "COMMENT",
    "REINSTATED": "COMMENT",
    "NEW_CARD_ISSUED": "COMMENT",
}
PRINT_EVENT_COLUMNS = (
    ("print_format", sa.String(length=16)),
    ("same_qr_code", sa.Boolean()),
    ("reason_code", sa.String(length=32)),
    ("from_status", sa.String(length=32)),
    ("qr_credential_id", sa.String(length=36)),
)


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


# The columns _who() reads, for a query over `sevadar s JOIN sangat p`.
WHO_COLUMNS = (
    "s.id, p.first_name, p.last_name, ("
    "SELECT a.external_id FROM external_identifier_alias a "
    "WHERE a.entity_type = 'sevadar' AND a.entity_uuid = s.id "
    "AND a.identifier_type IN ('HUMAN_REF', 'human_ref') "
    "AND a.valid_to IS NULL LIMIT 1) AS human_ref"
)


def _sevadar_batch(bind: sa.Connection, after_id: str) -> list[sa.Row]:
    return list(
        bind.execute(
            sa.text(
                f"SELECT {WHO_COLUMNS}, s.simsv1_card_id "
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


def _draft_candidates(bind: sa.Connection, after_id: str) -> list[sa.Row]:
    return list(
        bind.execute(
            sa.text(
                "SELECT s.id, s.card_id, p.centre_id, ("
                "SELECT q.id FROM qr_credential q WHERE q.sevadar_id = s.id "
                "AND q.status = 'ACTIVE' AND q.kind IN ('OPAQUE', 'LEGACY') "
                "ORDER BY q.issued_at DESC LIMIT 1) AS qr_id "
                "FROM sevadar s JOIN sangat p ON p.id = s.sangat_id "
                "WHERE s.id > :after AND s.card_id IS NOT NULL AND NOT EXISTS ("
                "SELECT 1 FROM id_card c WHERE c.sevadar_id = s.id) AND NOT EXISTS ("
                "SELECT 1 FROM id_card c WHERE c.centre_id = p.centre_id "
                "AND c.card_code = s.card_id) "
                "ORDER BY s.id LIMIT :limit"
            ),
            {"after": after_id, "limit": BATCH_SIZE},
        )
    )


def _draft_card_id(sevadar_id: str) -> str:
    return str(uuid.uuid5(DRAFT_CARD_NAMESPACE, sevadar_id))


def _draft_event_id(sevadar_id: str) -> str:
    return str(uuid.uuid5(DRAFT_CARD_NAMESPACE, f"{sevadar_id}:issued"))


def _insert_draft_batch(bind: sa.Connection, rows: list[sa.Row]) -> None:
    now = utc_now()
    cards = []
    events = []
    for row in rows:
        card_id = _draft_card_id(row.id)
        cards.append(
            {
                "id": card_id,
                "centre_id": row.centre_id,
                "sevadar_id": row.id,
                "card_code": row.card_id,
                "qr": row.qr_id,
                "now": now,
            }
        )
        events.append(
            {"id": _draft_event_id(row.id), "card": card_id, "centre_id": row.centre_id, "now": now}
        )
    bind.execute(
        sa.text(
            "INSERT INTO id_card (id, centre_id, sevadar_id, card_code, status, issued_at, "
            "qr_credential_id, active_key, created_by, created_at, updated_by, "
            "updated_at) VALUES (:id, :centre_id, :sevadar_id, :card_code, 'DRAFT', :now, :qr, "
            ":sevadar_id, 'system', :now, 'system', :now)"
        ),
        cards,
    )
    bind.execute(
        sa.text(
            "INSERT INTO id_card_event (id, id_card_id, centre_id, event_type, actor_user_id, "
            "source, occurred_at, created_by, created_at, updated_by, updated_at) VALUES "
            "(:id, :card, :centre_id, 'ISSUED', 'system', 'MIGRATION', :now, 'system', :now, "
            "'system', :now)"
        ),
        events,
    )


def _create_draft_cards(bind: sa.Connection) -> None:
    after_id = ""
    while True:
        rows = _draft_candidates(bind, after_id)
        if not rows:
            return
        _insert_draft_batch(bind, rows)
        after_id = rows[-1].id


def _log_sevadars_without_card(bind: sa.Connection) -> None:
    """Name each sevadar who cannot print: no screen can add the missing card row."""
    rows = bind.execute(
        sa.text(
            f"SELECT {WHO_COLUMNS}, s.card_id FROM sevadar s JOIN sangat p ON p.id = s.sangat_id "
            "WHERE s.card_id IS NOT NULL AND NOT EXISTS ("
            "SELECT 1 FROM id_card c WHERE c.sevadar_id = s.id) ORDER BY s.id LIMIT :limit"
        ),
        {"limit": LOG_LIMIT + 1},
    ).all()
    for row in rows[:LOG_LIMIT]:
        logger.warning(
            "Sevadar %s: card ID %s has no card row because another card holds that code; "
            "the card cannot be printed until a card row is added",
            _who(row),
            row.card_id,
        )
    if len(rows) > LOG_LIMIT:
        logger.warning(
            "More sevadars have a card ID but no card row; only the first %d are named",
            LOG_LIMIT,
        )


@contextmanager
def _events_mutable(bind: sa.Connection) -> Iterator[None]:
    for name, _ in EVENT_TRIGGERS:
        bind.execute(sa.text(f'DROP TRIGGER IF EXISTS "{name}"'))
    try:
        yield
    finally:
        for name, operation in EVENT_TRIGGERS:
            bind.execute(
                sa.text(
                    f'CREATE TRIGGER IF NOT EXISTS "{name}" BEFORE {operation} ON '
                    '"id_card_event" FOR EACH ROW BEGIN SELECT RAISE(ABORT, '
                    "'id_card_event is append-only'); END"
                )
            )


def _untouched_draft_cards(bind: sa.Connection, after_id: str) -> list[sa.Row]:
    """Not printed rows that nothing used since the upgrade: no print, no link, one event."""
    return list(
        bind.execute(
            sa.text(
                "SELECT c.id, c.sevadar_id FROM id_card c WHERE c.id > :after "
                "AND c.status = 'DRAFT' AND c.replaces_id IS NULL AND c.replaced_by_id IS NULL "
                "AND NOT EXISTS (SELECT 1 FROM id_card_batch_item b WHERE b.card_id = c.id) "
                "AND NOT EXISTS (SELECT 1 FROM id_card o "
                "WHERE o.replaces_id = c.id OR o.replaced_by_id = c.id) "
                "AND NOT EXISTS (SELECT 1 FROM id_card_event e WHERE e.id_card_id = c.id "
                "AND NOT (e.event_type = 'ISSUED' AND e.source = 'MIGRATION')) "
                "ORDER BY c.id LIMIT :limit"
            ),
            {"after": after_id, "limit": BATCH_SIZE},
        )
    )


def _delete_draft_cards(bind: sa.Connection) -> None:
    """Remove the rows the upgrade made; a used row stays and gets its card code back."""
    with _events_mutable(bind):
        after_id = ""
        while True:
            rows = _untouched_draft_cards(bind, after_id)
            if not rows:
                return
            after_id = rows[-1].id
            ids = [r.id for r in rows if r.id == _draft_card_id(r.sevadar_id)]
            if not ids:
                continue
            for table, column in (("id_card_event", "id_card_id"), ("id_card", "id")):
                statement = sa.text(f"DELETE FROM {table} WHERE {column} IN :ids").bindparams(
                    sa.bindparam("ids", expanding=True)
                )
                bind.execute(statement, {"ids": ids})


def _map_new_card_values(bind: sa.Connection) -> None:
    """Closed statuses become Returned; new event types keep their reason as a comment."""
    statuses = sa.text(
        "UPDATE id_card SET status = 'RETURNED', active_key = NULL WHERE status IN :statuses"
    ).bindparams(sa.bindparam("statuses", expanding=True))
    bind.execute(statuses, {"statuses": list(NEW_CARD_STATUSES)})
    with _events_mutable(bind):
        for new_type, old_type in OLD_EVENT_FOR_NEW.items():
            bind.execute(
                sa.text("UPDATE id_card_event SET event_type = :old WHERE event_type = :new"),
                {"old": old_type, "new": new_type},
            )


def _foreign_key_problems(bind: sa.Connection) -> Counter[tuple[str, str]]:
    return Counter((row[0], row[2]) for row in bind.exec_driver_sql("PRAGMA foreign_key_check"))


@contextmanager
def _sqlite_atomic(bind: sa.Connection) -> Iterator[None]:
    """Run the whole migration in one SQLite transaction, with foreign keys off.

    The table rebuilds need foreign keys off, and SQLite changes that setting only
    outside a transaction. pysqlite also runs DDL outside a transaction until the first
    data change. Without one explicit transaction, a failure part way left a database
    that was half migrated, with the card event triggers gone.
    """
    with op.get_context().autocommit_block():
        bind.exec_driver_sql("PRAGMA foreign_keys=OFF")
        try:
            bind.exec_driver_sql("BEGIN")
            try:
                before = _foreign_key_problems(bind)
                yield
                added = _foreign_key_problems(bind) - before
                if added:
                    raise RuntimeError(f"0143 left rows that point at missing rows: {dict(added)}")
            except BaseException:
                # Some errors (a full disk, for example) make SQLite roll back by itself.
                if bind.connection.driver_connection.in_transaction:
                    bind.exec_driver_sql("ROLLBACK")
                raise
            bind.exec_driver_sql("COMMIT")
        finally:
            bind.exec_driver_sql("PRAGMA foreign_keys=ON")


@contextmanager
def _sqlite_rebuild_guard(bind: sa.Connection) -> Iterator[None]:
    """Keep every trigger while SQLite rebuilds a table; _sqlite_atomic turns foreign keys off."""
    triggers = bind.execute(
        sa.text(
            "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND sql IS NOT NULL "
            "ORDER BY rowid"
        )
    ).all()
    for name, _ in triggers:
        bind.execute(sa.text(f'DROP TRIGGER IF EXISTS "{name}"'))
    try:
        yield
    finally:
        for name, statement in triggers:
            exists = bind.execute(
                sa.text("SELECT 1 FROM sqlite_master WHERE type = 'trigger' AND name = :n"),
                {"n": name},
            ).first()
            if exists is None:
                bind.execute(sa.text(statement))


def _delete_card_aliases(bind: sa.Connection) -> None:
    statement = sa.text(
        "DELETE FROM external_identifier_alias WHERE UPPER(identifier_type) IN :types"
    ).bindparams(sa.bindparam("types", expanding=True))
    bind.execute(statement, {"types": list(REMOVED_ALIAS_TYPES)})


def _has_unique(bind: sa.Connection, table: str, name: str) -> bool:
    return any(item["name"] == name for item in sa.inspect(bind).get_unique_constraints(table))


def _drop_old_card_columns(bind: sa.Connection) -> None:
    # A downgrade after use leaves the constraint out when card codes repeat.
    has_code_unique = _has_unique(bind, "id_card", CARD_CODE_UNIQUE)
    with _sqlite_rebuild_guard(bind):
        with op.batch_alter_table("id_card", recreate="auto") as batch_op:
            if has_code_unique:
                batch_op.drop_constraint(CARD_CODE_UNIQUE, type_="unique")
            batch_op.drop_index(CARD_CODE_INDEX)
            batch_op.drop_column("card_code")
        with op.batch_alter_table("sevadar", recreate="auto") as batch_op:
            batch_op.drop_index(SIMSV1_CARD_INDEX)
            batch_op.drop_column("simsv1_card_id")


def _restore_simsv1_card_id(bind: sa.Connection) -> None:
    op.add_column("sevadar", sa.Column("simsv1_card_id", sa.String(length=32), nullable=True))
    bind.execute(
        sa.text(
            "UPDATE sevadar SET simsv1_card_id = card_id "
            "WHERE simsv1_sevadar_id IS NOT NULL AND card_id IS NOT NULL"
        )
    )
    op.create_index(SIMSV1_CARD_INDEX, "sevadar", ["simsv1_card_id"])


def _restore_card_code(bind: sa.Connection) -> None:
    op.add_column("id_card", sa.Column("card_code", sa.String(length=64), nullable=True))
    # The old column was NOT NULL; a card whose sevadar has no card ID takes its own row ID.
    bind.execute(
        sa.text(
            "UPDATE id_card SET card_code = COALESCE("
            "(SELECT s.card_id FROM sevadar s WHERE s.id = id_card.sevadar_id), id)"
        )
    )
    repeated = bind.execute(
        sa.text("SELECT 1 FROM id_card GROUP BY centre_id, card_code HAVING COUNT(*) > 1 LIMIT 1")
    ).first()
    # Two cards for one sevadar now share a code, which the old constraint forbade.
    if repeated:
        logger.warning("Card codes repeat within a centre; %s not recreated", CARD_CODE_UNIQUE)
    with op.batch_alter_table("id_card", recreate="auto") as batch_op:
        batch_op.alter_column("card_code", existing_type=sa.String(length=64), nullable=False)
        batch_op.create_index(CARD_CODE_INDEX, ["card_code"])
        if not repeated:
            batch_op.create_unique_constraint(CARD_CODE_UNIQUE, ["centre_id", "card_code"])


def _restore_old_card_columns(bind: sa.Connection) -> None:
    with _sqlite_rebuild_guard(bind):
        _restore_simsv1_card_id(bind)
        _restore_card_code(bind)


def _rename_qr_value_column(bind: sa.Connection, direction: str) -> None:
    old_column, old_index, old_unique = QR_VALUE_NAMES[direction]
    new_column, new_index, new_unique = QR_VALUE_NAMES[
        "downgrade" if direction == "upgrade" else "upgrade"
    ]
    with _sqlite_rebuild_guard(bind):
        with op.batch_alter_table(QR_TABLE, recreate="auto") as batch_op:
            batch_op.drop_constraint(old_unique, type_="unique")
            batch_op.drop_index(old_index)
            batch_op.alter_column(
                old_column,
                new_column_name=new_column,
                existing_type=sa.String(length=64),
                existing_nullable=False,
            )
        with op.batch_alter_table(QR_TABLE, recreate="auto") as batch_op:
            batch_op.create_index(new_index, [new_column])
            batch_op.create_unique_constraint(new_unique, ["centre_id", new_column])


def _add_print_event_columns() -> None:
    for name, column_type in PRINT_EVENT_COLUMNS:
        op.add_column(EVENT_TABLE, sa.Column(name, column_type, nullable=True))


def _set_event_reason_length(bind: sa.Connection, direction: str) -> None:
    old, new = (
        EVENT_REASON_LENGTH["downgrade" if direction == "upgrade" else "upgrade"],
        EVENT_REASON_LENGTH[direction],
    )
    with _sqlite_rebuild_guard(bind):
        with op.batch_alter_table(EVENT_TABLE, recreate="always") as batch_op:
            batch_op.alter_column(
                "reason", existing_type=sa.String(length=old), type_=sa.String(length=new)
            )


def _drop_print_event_columns() -> None:
    for name, _ in reversed(PRINT_EVENT_COLUMNS):
        op.drop_column(EVENT_TABLE, name)


def upgrade() -> None:
    bind = op.get_bind()
    with _sqlite_atomic(bind):
        _upgrade(bind)


def downgrade() -> None:
    bind = op.get_bind()
    with _sqlite_atomic(bind):
        _downgrade(bind)


def _upgrade(bind: sa.Connection) -> None:
    op.add_column("sevadar", sa.Column("card_id", sa.String(length=32), nullable=True))
    _fill_card_ids(bind)
    op.create_index(CARD_ID_INDEX, "sevadar", ["card_id"], unique=True)
    _create_draft_cards(bind)
    _log_sevadars_without_card(bind)
    _delete_card_aliases(bind)
    _drop_old_card_columns(bind)
    _rename_qr_value_column(bind, "upgrade")
    _add_print_event_columns()
    _set_event_reason_length(bind, "upgrade")
    seed_permissions(bind, NEW_PERMISSIONS)
    _copy_grants(bind, "id_cards.write", PRINT_CODES)
    _copy_grants(bind, REMOVED_PERMISSION, ["qr_credential.reset"])
    _log_roles_losing_qr_access(bind)
    _delete_permissions(bind, [REMOVED_PERMISSION, EXPORT_PERMISSION])
    for code in OLD_DESCRIPTIONS:
        _set_description(bind, code, PERMISSIONS[code])


def _downgrade(bind: sa.Connection) -> None:
    _delete_draft_cards(bind)
    _map_new_card_values(bind)
    _drop_print_event_columns()
    _set_event_reason_length(bind, "downgrade")
    _restore_old_card_columns(bind)
    _rename_qr_value_column(bind, "downgrade")
    op.drop_index(CARD_ID_INDEX, table_name="sevadar")
    op.drop_column("sevadar", "card_id")
    _restore_removed_permission(bind)
    _restore_export_permission(bind)
    _delete_permissions(bind, NEW_PERMISSIONS)
    for code, description in OLD_DESCRIPTIONS.items():
        _set_description(bind, code, description)


def _restore_removed_permission(bind: sa.Connection) -> None:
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


def _restore_export_permission(bind: sa.Connection) -> None:
    # The grants cannot be rebuilt: upgrade deleted them and the role list is not kept.
    now = utc_now()
    bind.execute(
        sa.text(
            "INSERT INTO permission (id, code, module, description, created_at, updated_at) "
            "SELECT :id, :code, 'id_cards', :description, :now, :now "
            "WHERE NOT EXISTS (SELECT 1 FROM permission WHERE id = :id)"
        ),
        {
            "id": permission_id(EXPORT_PERMISSION),
            "code": EXPORT_PERMISSION,
            "description": EXPORT_DESCRIPTION,
            "now": now,
        },
    )
