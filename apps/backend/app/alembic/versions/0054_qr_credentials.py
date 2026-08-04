"""Move QR tokens into digest-backed credential history.

Revision ID: 0054_qr_credentials
Revises: 0053_utc_datetime_authority
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import uuid
from datetime import UTC, datetime
from importlib import import_module

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text

from app.core.config import settings

revision = "0054_qr_credentials"
down_revision = "0053_utc_datetime_authority"
branch_labels = None
depends_on = None

CHAR36 = sa.String(36)
NOW = datetime.now(UTC)


def _digest(token: str) -> str:
    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        token.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _legacy_card_number(token: str) -> str | None:
    try:
        padded = token + "=" * (-len(token) % 4)
        decoded = base64.urlsafe_b64decode(padded).decode("utf-8")
    except binascii.Error:
        return None
    except UnicodeDecodeError:
        return None
    except ValueError:
        return None
    number = decoded.split(":", 1)[0]
    return number if number.isdigit() else None


def _utc_datetime(value: datetime | str | None) -> datetime | None:
    if value is None:
        return None
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _legacy_token_digests(bind) -> set[tuple[str, str]]:
    rows = bind.execute(
        text(
            "SELECT COALESCE(alias.site_scope, sangat.centre_id) AS centre_id, "
            "alias.external_id FROM external_identifier_alias AS alias "
            "JOIN sevadar ON sevadar.id = alias.entity_uuid "
            "JOIN sangat ON sangat.id = sevadar.sangat_id "
            "WHERE alias.entity_type = 'sevadar' AND alias.identifier_type = 'CARD_CODE'"
        )
    ).all()
    return {(row.centre_id, _digest(row.external_id)) for row in rows}


def _centre_for_sevadar(bind, sevadar_id: str) -> str:
    centre_id = bind.execute(
        text(
            "SELECT sangat.centre_id FROM sevadar "
            "JOIN sangat ON sangat.id = sevadar.sangat_id "
            "WHERE sevadar.id = :sevadar_id"
        ),
        {"sevadar_id": sevadar_id},
    ).scalar_one_or_none()
    if centre_id is None:
        raise RuntimeError(f"QR credential migration cannot scope sevadar {sevadar_id}")
    return centre_id


def _insert_credential(
    bind,
    *,
    sevadar_id: str,
    centre_id: str,
    token: str,
    kind: str,
    status: str,
    issued_at: datetime,
    expires_at: datetime | None = None,
    revoked_at: datetime | None = None,
    replacement_for_id: str | None = None,
    revocation_reason: str | None = None,
    active_key: str | None = None,
) -> str:
    credential_id = str(uuid.uuid7())
    bind.execute(
        text(
            "INSERT INTO qr_credential "
            "(id, sevadar_id, centre_id, token_digest, kind, status, issued_at, "
            "expires_at, revoked_at, replacement_for_id, revocation_reason, active_key, "
            "created_by, created_at, updated_by, updated_at) VALUES "
            "(:id, :sevadar_id, :centre_id, :token_digest, :kind, :status, :issued_at, "
            ":expires_at, :revoked_at, :replacement_for_id, :revocation_reason, :active_key, "
            "NULL, :created_at, NULL, :updated_at)"
        ),
        {
            "id": credential_id,
            "sevadar_id": sevadar_id,
            "centre_id": centre_id,
            "token_digest": _digest(token),
            "kind": kind,
            "status": status,
            "issued_at": issued_at,
            "expires_at": expires_at,
            "revoked_at": revoked_at,
            "replacement_for_id": replacement_for_id,
            "revocation_reason": revocation_reason,
            "active_key": active_key,
            "created_at": NOW,
            "updated_at": NOW,
        },
    )
    return credential_id


def _create_table() -> None:
    op.create_table(
        "qr_credential",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("sevadar_id", CHAR36, sa.ForeignKey("sevadar.id"), nullable=False),
        sa.Column("centre_id", CHAR36, sa.ForeignKey("centre.id"), nullable=False),
        sa.Column("token_digest", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("replacement_for_id", CHAR36, nullable=True),
        sa.Column("revocation_reason", sa.String(200), nullable=True),
        sa.Column("active_key", CHAR36, nullable=True),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "centre_id",
            "token_digest",
            name="uq_qr_credential_centre_digest",
        ),
        sa.UniqueConstraint("active_key", name="uq_qr_credential_active_key"),
    )
    for column in (
        "sevadar_id",
        "centre_id",
        "token_digest",
        "kind",
        "status",
        "issued_at",
        "expires_at",
        "revoked_at",
        "replacement_for_id",
        "active_key",
    ):
        op.create_index(f"ix_qr_credential_{column}", "qr_credential", [column])


def _migrate_existing_opaque_tokens(bind) -> None:
    legacy_digests = _legacy_token_digests(bind)
    rows = bind.execute(
        text(
            "SELECT id, qr_code, previous_qr_code, created_at "
            "FROM sevadar WHERE qr_code IS NOT NULL OR previous_qr_code IS NOT NULL "
            "ORDER BY id"
        )
    ).mappings()
    for row in rows:
        centre_id = _centre_for_sevadar(bind, row["id"])
        previous_id = None
        if (
            row["previous_qr_code"]
            and (
                centre_id,
                _digest(row["previous_qr_code"]),
            )
            not in legacy_digests
        ):
            previous_id = _insert_credential(
                bind,
                sevadar_id=row["id"],
                centre_id=centre_id,
                token=row["previous_qr_code"],
                kind="OPAQUE",
                status="REPLACED",
                issued_at=row["created_at"] or NOW,
                revoked_at=NOW,
                revocation_reason="migrated_previous",
            )
        if row["qr_code"] and (centre_id, _digest(row["qr_code"])) not in legacy_digests:
            _insert_credential(
                bind,
                sevadar_id=row["id"],
                centre_id=centre_id,
                token=row["qr_code"],
                kind="OPAQUE",
                status="ACTIVE",
                issued_at=row["created_at"] or NOW,
                replacement_for_id=previous_id,
                active_key=row["id"],
            )


def _migrate_legacy_card_tokens(bind) -> None:
    rows = bind.execute(
        text(
            "SELECT alias.id, alias.entity_uuid, alias.external_id, alias.valid_from, "
            "alias.valid_to, "
            "COALESCE(alias.site_scope, sangat.centre_id) AS centre_id "
            "FROM external_identifier_alias AS alias "
            "JOIN sevadar ON sevadar.id = alias.entity_uuid "
            "JOIN sangat ON sangat.id = sevadar.sangat_id "
            "WHERE alias.entity_type = 'sevadar' AND alias.identifier_type = 'CARD_CODE' "
            "ORDER BY alias.id"
        )
    ).mappings()
    seen: set[tuple[str, str]] = set()
    for row in rows:
        key = (row["centre_id"], _digest(row["external_id"]))
        if key in seen:
            raise RuntimeError(
                "Duplicate legacy QR digest requires review: "
                f"centre={row['centre_id']} digest={key[1]}"
            )
        seen.add(key)
        issued_at = _utc_datetime(row["valid_from"]) or NOW
        expires_at = _utc_datetime(row["valid_to"])
        expired = expires_at is not None and expires_at <= NOW
        previous_id = bind.execute(
            text(
                "SELECT id FROM qr_credential WHERE sevadar_id = :sevadar_id "
                "AND kind = 'OPAQUE' AND status = 'REPLACED' "
                "ORDER BY created_at, id LIMIT 1"
            ),
            {"sevadar_id": row["entity_uuid"]},
        ).scalar_one_or_none()
        _insert_credential(
            bind,
            sevadar_id=row["entity_uuid"],
            centre_id=row["centre_id"],
            token=row["external_id"],
            kind="LEGACY",
            status="EXPIRED" if expired else "ACTIVE",
            issued_at=issued_at,
            expires_at=expires_at,
            revoked_at=expires_at if expired else None,
            replacement_for_id=previous_id,
            revocation_reason="expired" if expired else None,
        )
        card_number = _legacy_card_number(row["external_id"])
        alias_type = "CARD_NUMBER" if card_number is not None else "CARD_CODE_DIGEST"
        alias_value = card_number or _digest(row["external_id"])
        bind.execute(
            text(
                "UPDATE external_identifier_alias SET identifier_type = :identifier_type, "
                "external_id = :external_id, active_key = NULL WHERE id = :alias_id"
            ),
            {
                "alias_id": row["id"],
                "identifier_type": alias_type,
                "external_id": alias_value,
            },
        )


def _validate_migration_input(bind) -> None:
    """Reject credential collisions before MySQL can commit table DDL."""
    legacy_digests = _legacy_token_digests(bind)
    seen_aliases: set[tuple[str, str]] = set()
    seen_card_numbers: set[tuple[str, str]] = set()
    alias_rows = bind.execute(
        text(
            "SELECT alias.entity_uuid, alias.external_id, "
            "COALESCE(alias.site_scope, sangat.centre_id) AS centre_id "
            "FROM external_identifier_alias AS alias "
            "JOIN sevadar ON sevadar.id = alias.entity_uuid "
            "JOIN sangat ON sangat.id = sevadar.sangat_id "
            "WHERE alias.entity_type = 'sevadar' AND alias.identifier_type = 'CARD_CODE'"
        )
    ).mappings()
    for row in alias_rows:
        key = (row["centre_id"], _digest(row["external_id"]))
        if key in seen_aliases:
            raise RuntimeError(
                "Duplicate legacy QR digest requires review: "
                f"centre={row['centre_id']} digest={key[1]}"
            )
        seen_aliases.add(key)
        card_number = _legacy_card_number(row["external_id"])
        if card_number is not None:
            number_key = (row["centre_id"], card_number)
            if number_key in seen_card_numbers:
                raise RuntimeError(
                    "Duplicate legacy card number requires review: "
                    f"centre={row['centre_id']} card_number={card_number}"
                )
            seen_card_numbers.add(number_key)

    seen_opaque: set[tuple[str, str]] = set()
    rows = bind.execute(
        text(
            "SELECT sevadar.id, sangat.centre_id, sevadar.qr_code, "
            "sevadar.previous_qr_code FROM sevadar "
            "JOIN sangat ON sangat.id = sevadar.sangat_id "
            "WHERE sevadar.qr_code IS NOT NULL OR sevadar.previous_qr_code IS NOT NULL"
        )
    ).mappings()
    for row in rows:
        for token in (row["previous_qr_code"], row["qr_code"]):
            if not token:
                continue
            key = (row["centre_id"], _digest(token))
            if key in legacy_digests:
                continue
            if key in seen_opaque:
                raise RuntimeError(
                    "Duplicate opaque QR digest requires review: "
                    f"centre={row['centre_id']} digest={key[1]}"
                )
            seen_opaque.add(key)


def _drop_plaintext_columns() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        scope_triggers = (
            "trg_seva_scope_insert",
            "trg_seva_scope_update",
            "trg_event_seva_scope_update",
            "trg_sangat_seva_scope_update",
            "trg_sevadar_seva_scope_update",
            "trg_seva_area_seva_scope_update",
        )
        for trigger in scope_triggers:
            op.execute(f'DROP TRIGGER IF EXISTS "{trigger}"')
        with op.get_context().autocommit_block():
            bind.exec_driver_sql("PRAGMA foreign_keys=OFF")
            with op.batch_alter_table("sevadar", recreate="always") as batch_op:
                batch_op.drop_column("previous_qr_code")
                batch_op.drop_column("qr_code")
            bind.exec_driver_sql("PRAGMA foreign_keys=ON")
        import_module(
            "app.alembic.versions.0052_seva_assignment_integrity"
        )._create_sqlite_triggers()
        return
    if bind.dialect.name == "mysql":
        op.drop_column("sevadar", "previous_qr_code")
        op.drop_column("sevadar", "qr_code")
        return
    raise RuntimeError(f"QR credential migration is not implemented for {bind.dialect.name}")


def _restore_sqlite_sevadar_triggers() -> None:
    op.execute(
        """CREATE TRIGGER IF NOT EXISTS "trg_sevadar_updated_at_not_null"
        BEFORE UPDATE OF "updated_at" ON "sevadar"
        FOR EACH ROW WHEN NEW."updated_at" IS NULL BEGIN
            SELECT RAISE(ABORT, 'updated_at cannot be NULL');
        END"""
    )
    op.execute(
        """CREATE TRIGGER IF NOT EXISTS "trg_sevadar_updated_at"
        AFTER UPDATE ON "sevadar"
        FOR EACH ROW WHEN NEW."updated_at" IS NOT STRFTIME('%Y-%m-%d %H:%M:%S', 'now') BEGIN
            UPDATE "sevadar" SET "updated_at" = STRFTIME('%Y-%m-%d %H:%M:%S', 'now')
            WHERE "id" = NEW."id";
        END"""
    )
    op.execute(
        """CREATE TRIGGER IF NOT EXISTS "trg_sevadar_seva_scope_update"
        BEFORE UPDATE OF "sangat_id" ON "sevadar"
        FOR EACH ROW
        WHEN EXISTS (
            SELECT 1 FROM "seva" AS seva
            JOIN "event" AS event ON event."id" = seva."event_id"
            JOIN "sangat" AS sangat ON sangat."id" = NEW."sangat_id"
            WHERE seva."sevadar_id" = OLD."id"
            AND event."centre_id" <> sangat."centre_id"
        ) BEGIN
            SELECT RAISE(ABORT, 'sevadar move would invalidate seva assignment');
        END"""
    )


def upgrade() -> None:
    _validate_migration_input(op.get_bind())
    _create_table()
    bind = op.get_bind()
    _migrate_existing_opaque_tokens(bind)
    _migrate_legacy_card_tokens(bind)
    _drop_plaintext_columns()
    if bind.dialect.name == "sqlite":
        _restore_sqlite_sevadar_triggers()


def downgrade() -> None:
    raise RuntimeError(
        "0054 QR credential history is non-destructive; restore a pre-migration backup instead"
    )
