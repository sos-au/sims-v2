"""Add centre-scoped identifier namespaces and external aliases.

Revision ID: 0034_identifier_aliases
Revises: 0033_username_login_identity
Create Date: 2026-07-30
"""

import base64
import hashlib
import json
import re
import uuid
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "0034_identifier_aliases"
down_revision = "0033_username_login_identity"
branch_labels = None
depends_on = None

CHAR36 = sa.String(36)
NOW = datetime.now(UTC)


def _uuid7() -> str:
    return str(uuid.uuid7())


def _active_key(
    source_system: str,
    namespace: str,
    entity_type: str,
    external_id: str,
    site_scope: str,
) -> str:
    payload = json.dumps(
        [source_system, namespace, entity_type, external_id, site_scope],
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode()
    return hashlib.sha256(payload).hexdigest()


def _insert_alias(bind, values: dict) -> None:
    bind.execute(
        sa.text(
            "INSERT INTO external_identifier_alias "
            "(id, source_system, namespace, identifier_type, entity_type, external_id, "
            "site_scope, entity_uuid, valid_from, valid_to, source_row, migration_run, "
            "confidence, provenance, active_key, created_by, created_at, updated_by, updated_at) "
            "VALUES (:id, :source_system, :namespace, :identifier_type, :entity_type, "
            ":external_id, :site_scope, :entity_uuid, :valid_from, NULL, :source_row, "
            ":migration_run, :confidence, :provenance, :active_key, NULL, :created_at, "
            "NULL, :updated_at)"
        ),
        values,
    )


def _set_sqlite_foreign_keys(enabled: bool) -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        bind.exec_driver_sql(f"PRAGMA foreign_keys={'ON' if enabled else 'OFF'}")


def _backfill_human_refs(bind) -> None:
    centres = bind.execute(sa.text("SELECT id, code FROM centre ORDER BY id")).mappings().all()
    entity_queries = {
        "member": ("SELECT id FROM member WHERE centre_id = :centre_id ORDER BY id"),
        "family": "SELECT id FROM family WHERE centre_id = :centre_id ORDER BY id",
        "sevadar": (
            "SELECT s.id FROM sevadar s JOIN member m ON m.id = s.member_id "
            "WHERE m.centre_id = :centre_id ORDER BY s.id"
        ),
    }
    prefixes = {"member": "SGT", "family": "FAM", "sevadar": "SVD"}
    for centre in centres:
        for entity_type, query in entity_queries.items():
            namespace_id = _uuid7()
            prefix = f"{prefixes[entity_type]}-{centre['code'].upper()}"
            bind.execute(
                sa.text(
                    "INSERT INTO identifier_namespace "
                    "(id, centre_id, entity_type, prefix, next_sequence, writer_epoch, "
                    "writer_id, lease_id, lease_expires_at, created_by, created_at, "
                    "updated_by, updated_at) VALUES "
                    "(:id, :centre_id, :entity_type, :prefix, :next_sequence, 0, "
                    "NULL, NULL, NULL, NULL, :created_at, NULL, :updated_at)"
                ),
                {
                    "id": namespace_id,
                    "centre_id": centre["id"],
                    "entity_type": entity_type,
                    "prefix": prefix,
                    "next_sequence": 1,
                    "created_at": NOW,
                    "updated_at": NOW,
                },
            )
            rows = bind.execute(sa.text(query), {"centre_id": centre["id"]}).mappings().all()
            for sequence, row in enumerate(rows, start=1):
                external_id = f"{prefix}-{sequence:06d}"
                _insert_alias(
                    bind,
                    {
                        "id": _uuid7(),
                        "source_system": "sims",
                        "namespace": prefix,
                        "identifier_type": "HUMAN_REF",
                        "entity_type": entity_type,
                        "external_id": external_id,
                        "site_scope": centre["id"],
                        "entity_uuid": row["id"],
                        "valid_from": NOW,
                        "source_row": row["id"],
                        "migration_run": "0034_identifier_aliases",
                        "confidence": "authoritative",
                        "provenance": json.dumps({"source": "current_sims_uuid"}),
                        "active_key": _active_key(
                            "sims", prefix, entity_type, external_id, centre["id"]
                        ),
                        "created_at": NOW,
                        "updated_at": NOW,
                    },
                )
            bind.execute(
                sa.text(
                    "UPDATE identifier_namespace SET next_sequence = :next_sequence, "
                    "updated_at = :updated_at WHERE id = :id"
                ),
                {"id": namespace_id, "next_sequence": len(rows) + 1, "updated_at": NOW},
            )


def _decoded_legacy_qr_id(value: str | None) -> str | None:
    if not value:
        return None
    try:
        decoded = base64.b64decode(value, validate=True).decode()
    except (ValueError, UnicodeDecodeError):
        return None
    match = re.match(r"^(\d+):(\d+)$", decoded)
    return match.group(1) if match else None


def _backfill_legacy_sevadar_aliases(bind) -> None:
    rows = (
        bind.execute(
            sa.text(
                "SELECT s.id, s.legacy_sevadar_id, s.qr_code, m.centre_id "
                "FROM sevadar s JOIN member m ON m.id = s.member_id "
                "WHERE m.centre_id IS NOT NULL"
            )
        )
        .mappings()
        .all()
    )
    seen: set[tuple[str, str]] = set()
    for row in rows:
        aliases = []
        raw_id = _decoded_legacy_qr_id(row["qr_code"])
        if raw_id is not None and row["legacy_sevadar_id"] is not None:
            if int(raw_id) != row["legacy_sevadar_id"]:
                raise RuntimeError(f"Legacy sevadar ID mismatch requires review: {row['id']}")
        if raw_id is not None or row["legacy_sevadar_id"] is not None:
            aliases.append(
                (
                    "legacy_django",
                    "sevadar",
                    "LEGACY",
                    raw_id or str(row["legacy_sevadar_id"]),
                )
            )
        if raw_id is not None:
            aliases.append(("legacy_qr", "qr", "CARD_CODE", row["qr_code"]))
        for source_system, namespace, identifier_type, external_id in aliases:
            collision_key = (f"{source_system}|{namespace}|{external_id}", row["centre_id"])
            if collision_key in seen:
                raise RuntimeError(f"Duplicate legacy identifier requires review: {collision_key}")
            seen.add(collision_key)
            _insert_alias(
                bind,
                {
                    "id": _uuid7(),
                    "source_system": source_system,
                    "namespace": namespace,
                    "identifier_type": identifier_type,
                    "entity_type": "sevadar",
                    "external_id": external_id,
                    "site_scope": row["centre_id"],
                    "entity_uuid": row["id"],
                    "valid_from": NOW,
                    "source_row": row["id"],
                    "migration_run": "0034_identifier_aliases",
                    "confidence": "migrated",
                    "provenance": json.dumps({"source": source_system}),
                    "active_key": _active_key(
                        source_system, namespace, "sevadar", external_id, row["centre_id"]
                    ),
                    "created_at": NOW,
                    "updated_at": NOW,
                },
            )


def upgrade() -> None:
    _set_sqlite_foreign_keys(False)
    duplicate_codes = (
        op.get_bind()
        .execute(sa.text("SELECT lower(code) FROM centre GROUP BY lower(code) HAVING COUNT(*) > 1"))
        .all()
    )
    if duplicate_codes:
        raise RuntimeError(f"Centre code collision requires review: {duplicate_codes}")
    op.execute("UPDATE centre SET code = UPPER(code)")
    with op.batch_alter_table("centre") as batch_op:
        batch_op.create_check_constraint("ck_centre_code_upper", "code = UPPER(code)")

    op.create_table(
        "identifier_namespace",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("centre_id", CHAR36, sa.ForeignKey("centre.id"), nullable=False),
        sa.Column("entity_type", sa.String(30), nullable=False),
        sa.Column("prefix", sa.String(30), nullable=False),
        sa.Column("next_sequence", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("writer_epoch", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("writer_id", sa.String(100), nullable=True),
        sa.Column("lease_id", CHAR36, nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("centre_id", "entity_type", name="uq_identifier_namespace_scope"),
    )
    op.create_index("ix_identifier_namespace_centre_id", "identifier_namespace", ["centre_id"])

    op.create_table(
        "external_identifier_alias",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("source_system", sa.String(50), nullable=False),
        sa.Column("namespace", sa.String(100), nullable=False),
        sa.Column("identifier_type", sa.String(30), nullable=False),
        sa.Column("entity_type", sa.String(30), nullable=False),
        sa.Column("external_id", sa.String(255), nullable=False),
        sa.Column("site_scope", CHAR36, sa.ForeignKey("centre.id"), nullable=True),
        sa.Column("entity_uuid", CHAR36, nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_row", sa.String(255), nullable=True),
        sa.Column("migration_run", sa.String(100), nullable=True),
        sa.Column("confidence", sa.String(30), nullable=True),
        sa.Column("provenance", sa.JSON(), nullable=False),
        sa.Column("active_key", sa.String(600), nullable=True),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("active_key", name="uq_external_identifier_active_key"),
    )
    for column in (
        "source_system",
        "namespace",
        "identifier_type",
        "entity_type",
        "external_id",
        "site_scope",
        "entity_uuid",
        "valid_from",
        "valid_to",
        "active_key",
    ):
        op.create_index(
            f"ix_external_identifier_alias_{column}", "external_identifier_alias", [column]
        )

    bind = op.get_bind()
    _backfill_human_refs(bind)
    _backfill_legacy_sevadar_aliases(bind)


def downgrade() -> None:
    raise RuntimeError(
        "0034 identifier history is non-destructive; restore a pre-migration backup instead"
    )
