"""Reconcile certificate, family and physical-card domain integrity.

Revision ID: 0072_domain_integrity
Revises: 0071_attendance_report
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0072_domain_integrity"
down_revision = "0071_attendance_report"
branch_labels = None
depends_on = None


def _normalise_certificate_codes() -> None:
    conn = op.get_bind()
    rows = conn.execute(
        sa.text(
            "SELECT id, centre_id, code FROM certificate_type "
            "WHERE code IS NOT NULL ORDER BY centre_id, id"
        )
    ).mappings()
    seen: set[tuple[str, str]] = set()
    for row in rows:
        code = (row["code"] or "").strip().upper() or None
        if code is None:
            conn.execute(
                sa.text("UPDATE certificate_type SET code = NULL WHERE id = :id"),
                {"id": row["id"]},
            )
            continue
        key = (row["centre_id"], code)
        if key in seen:
            # Preserve first catalogue entry; force duplicate reclassification.
            conn.execute(
                sa.text("UPDATE certificate_type SET code = NULL WHERE id = :id"),
                {"id": row["id"]},
            )
            continue
        seen.add(key)
        if code != row["code"]:
            conn.execute(
                sa.text("UPDATE certificate_type SET code = :code WHERE id = :id"),
                {"code": code, "id": row["id"]},
            )


def _repair_family_address_backfill() -> None:
    conn = op.get_bind()
    active_address = (
        "SELECT NULLIF(TRIM(COALESCE(a.{field}, '')), '') "
        "FROM family_sangat fm "
        "JOIN sangat m ON m.id = fm.sangat_id AND m.deleted_at IS NULL "
        "JOIN sangat_address a ON a.sangat_id = fm.sangat_id "
        "WHERE fm.family_id = family.id AND a.is_primary = 1 "
        "ORDER BY a.created_at, a.id LIMIT 1"
    )
    for field in ("suburb", "state", "postcode"):
        deleted_match = (
            "EXISTS (SELECT 1 FROM family_sangat fm_deleted "
            "JOIN sangat m_deleted ON m_deleted.id = fm_deleted.sangat_id "
            "AND m_deleted.deleted_at IS NOT NULL "
            "JOIN sangat_address a_deleted ON a_deleted.sangat_id = fm_deleted.sangat_id "
            f"WHERE fm_deleted.family_id = family.id AND a_deleted.is_primary = 1 "
            f"AND NULLIF(TRIM(COALESCE(a_deleted.{field}, '')), '') = family.{field})"
        )
        conn.execute(
            sa.text(
                f"UPDATE family SET {field} = ({active_address.format(field=field)}) "
                f"WHERE (family.{field} IS NULL OR {deleted_match}) "
                f"AND EXISTS ({active_address.format(field=field)})"
            )
        )


def _repair_card_references() -> None:
    conn = op.get_bind()
    conn.execute(
        sa.text(
            "UPDATE id_card SET replaced_by_id = NULL "
            "WHERE replaced_by_id IS NOT NULL AND NOT EXISTS "
            "(SELECT 1 FROM id_card target WHERE target.id = id_card.replaced_by_id)"
        )
    )
    conn.execute(
        sa.text(
            "UPDATE id_card SET replaces_id = NULL "
            "WHERE replaces_id IS NOT NULL AND NOT EXISTS "
            "(SELECT 1 FROM id_card target WHERE target.id = id_card.replaces_id)"
        )
    )
    conn.execute(
        sa.text(
            "UPDATE id_card_event SET batch_id = NULL "
            "WHERE batch_id IS NOT NULL AND NOT EXISTS "
            "(SELECT 1 FROM id_card_batch batch WHERE batch.id = id_card_event.batch_id)"
        )
    )


def _reconcile_batch_numbers() -> None:
    conn = op.get_bind()
    duplicate_groups = conn.execute(
        sa.text(
            "SELECT centre_id, batch_number FROM id_card_batch "
            "GROUP BY centre_id, batch_number HAVING COUNT(*) > 1"
        )
    ).all()
    for centre_id, batch_number in duplicate_groups:
        rows = conn.execute(
            sa.text(
                "SELECT id FROM id_card_batch WHERE centre_id = :centre_id "
                "AND batch_number = :batch_number ORDER BY id"
            ),
            {"centre_id": centre_id, "batch_number": batch_number},
        ).all()
        for row in rows[1:]:
            suffix = f"-DUP-{row[0]}"
            replacement = f"{batch_number[: 64 - len(suffix)]}{suffix}"
            conn.execute(
                sa.text("UPDATE id_card_batch SET batch_number = :replacement WHERE id = :id"),
                {"replacement": replacement, "id": row[0]},
            )


def _add_card_foreign_keys(*, sqlite_foreign_keys_disabled: bool = False) -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        foreign_keys_enabled = False
        if not sqlite_foreign_keys_disabled:
            foreign_keys_enabled = bool(bind.exec_driver_sql("PRAGMA foreign_keys").scalar())
            bind.exec_driver_sql("PRAGMA foreign_keys = OFF")
        try:
            with op.batch_alter_table("id_card", recreate="always") as batch:
                batch.create_foreign_key(
                    "fk_id_card_replaced_by_id",
                    "id_card",
                    ["replaced_by_id"],
                    ["id"],
                )
                batch.create_foreign_key(
                    "fk_id_card_replaces_id",
                    "id_card",
                    ["replaces_id"],
                    ["id"],
                )
            with op.batch_alter_table("id_card_event", recreate="always") as batch:
                batch.create_foreign_key(
                    "fk_id_card_event_batch_id",
                    "id_card_batch",
                    ["batch_id"],
                    ["id"],
                )
        finally:
            if not sqlite_foreign_keys_disabled:
                bind.exec_driver_sql(f"PRAGMA foreign_keys = {1 if foreign_keys_enabled else 0}")
        return
    if bind.dialect.name != "mysql":
        raise RuntimeError(
            f"ID-card foreign-key enforcement is not implemented for {bind.dialect.name}"
        )
    op.create_foreign_key(
        "fk_id_card_replaced_by_id", "id_card", "id_card", ["replaced_by_id"], ["id"]
    )
    op.create_foreign_key("fk_id_card_replaces_id", "id_card", "id_card", ["replaces_id"], ["id"])
    op.create_foreign_key(
        "fk_id_card_event_batch_id",
        "id_card_event",
        "id_card_batch",
        ["batch_id"],
        ["id"],
    )


def _create_event_append_only_triggers() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        bind.execute(
            sa.text(
                'CREATE TRIGGER IF NOT EXISTS "trg_id_card_event_no_update" '
                'BEFORE UPDATE ON "id_card_event" FOR EACH ROW BEGIN '
                "SELECT RAISE(ABORT, 'id_card_event is append-only'); END"
            )
        )
        bind.execute(
            sa.text(
                'CREATE TRIGGER IF NOT EXISTS "trg_id_card_event_no_delete" '
                'BEFORE DELETE ON "id_card_event" FOR EACH ROW BEGIN '
                "SELECT RAISE(ABORT, 'id_card_event is append-only'); END"
            )
        )
        return
    if bind.dialect.name != "mysql":
        raise RuntimeError(
            f"ID-card event append-only enforcement is not implemented for {bind.dialect.name}"
        )
    bind.execute(
        sa.text(
            "CREATE TRIGGER `trg_id_card_event_no_update` "
            "BEFORE UPDATE ON `id_card_event` FOR EACH ROW BEGIN "
            "IF COALESCE(@sims_allow_id_card_event_mutation, 0) = 0 THEN "
            "SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'id_card_event is append-only'; "
            "END IF; END"
        )
    )
    bind.execute(
        sa.text(
            "CREATE TRIGGER `trg_id_card_event_no_delete` "
            "BEFORE DELETE ON `id_card_event` FOR EACH ROW BEGIN "
            "IF COALESCE(@sims_allow_id_card_event_mutation, 0) = 0 THEN "
            "SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'id_card_event is append-only'; "
            "END IF; END"
        )
    )


def _drop_event_append_only_triggers() -> None:
    bind = op.get_bind()
    quote = "`" if bind.dialect.name == "mysql" else '"'
    for name in ("trg_id_card_event_no_update", "trg_id_card_event_no_delete"):
        bind.execute(sa.text(f"DROP TRIGGER IF EXISTS {quote}{name}{quote}"))


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        foreign_keys_enabled = bool(bind.exec_driver_sql("PRAGMA foreign_keys").scalar())
        bind.exec_driver_sql("PRAGMA foreign_keys = OFF")
        try:
            _repair_card_references()
            _reconcile_batch_numbers()
            _add_card_foreign_keys(sqlite_foreign_keys_disabled=True)
            _create_event_append_only_triggers()
            _normalise_certificate_codes()
            _repair_family_address_backfill()
        finally:
            bind.exec_driver_sql(f"PRAGMA foreign_keys = {1 if foreign_keys_enabled else 0}")
    else:
        _repair_card_references()
        _reconcile_batch_numbers()
        _add_card_foreign_keys()
        _create_event_append_only_triggers()
        _normalise_certificate_codes()
        _repair_family_address_backfill()
    op.create_index(
        "uq_certificate_type_centre_code",
        "certificate_type",
        ["centre_id", "code"],
        unique=True,
    )
    op.create_index("ix_id_card_event_batch_id", "id_card_event", ["batch_id"])
    op.create_index(
        "uq_id_card_batch_centre_number",
        "id_card_batch",
        ["centre_id", "batch_number"],
        unique=True,
    )


def downgrade() -> None:
    _drop_event_append_only_triggers()
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("id_card_event", recreate="always") as batch:
            batch.drop_constraint("fk_id_card_event_batch_id", type_="foreignkey")
        with op.batch_alter_table("id_card", recreate="always") as batch:
            batch.drop_constraint("fk_id_card_replaces_id", type_="foreignkey")
            batch.drop_constraint("fk_id_card_replaced_by_id", type_="foreignkey")
    elif bind.dialect.name == "mysql":
        op.drop_constraint("fk_id_card_event_batch_id", "id_card_event", type_="foreignkey")
        op.drop_constraint("fk_id_card_replaces_id", "id_card", type_="foreignkey")
        op.drop_constraint("fk_id_card_replaced_by_id", "id_card", type_="foreignkey")
    op.drop_index("uq_id_card_batch_centre_number", table_name="id_card_batch")
    op.drop_index("ix_id_card_event_batch_id", table_name="id_card_event")
    op.drop_index("uq_certificate_type_centre_code", table_name="certificate_type")
