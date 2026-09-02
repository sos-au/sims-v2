"""Replace imported taxonomy codes with canonical internal references."""

from __future__ import annotations

import re
from collections import defaultdict
from importlib import import_module

import sqlalchemy as sa
from alembic import op

revision = "0121_canonical_reference_codes"
down_revision = "0120_sevadar_attendance_corrections"
branch_labels = None
depends_on = None

_MAX_REFERENCE_LENGTH = 120


def _canonical_reference(value: str) -> str:
    reference = re.sub(r"[^a-z0-9]+", "_", value.strip().casefold()).strip("_")
    return (reference or "item")[:_MAX_REFERENCE_LENGTH].rstrip("_") or "item"


def _reference_for_name(name: str, prefix: str | None, used: set[str]) -> str:
    raw_prefix = f"{prefix.strip().strip('.')}." if prefix and prefix.strip(".") else ""
    prefix_text = raw_prefix[:119]
    base_budget = max(1, _MAX_REFERENCE_LENGTH - len(prefix_text))
    base = _canonical_reference(name)[:base_budget]
    candidate = f"{prefix_text}{base}"
    suffix_number = 2
    while candidate in used:
        suffix = f"_{suffix_number}"
        prefix_limit = max(0, _MAX_REFERENCE_LENGTH - len(suffix) - len(base))
        collision_prefix = prefix_text[:prefix_limit]
        base_limit = max(1, _MAX_REFERENCE_LENGTH - len(collision_prefix) - len(suffix))
        candidate = f"{collision_prefix}{base[:base_limit]}{suffix}"
        suffix_number += 1
    used.add(candidate)
    return candidate


def _reserved_event_type_code(value: str) -> str | None:
    legacy_code = _canonical_reference(value)
    return {
        "regs": "regular_seva",
        "regular_seva": "regular_seva",
        "mastr": "master_tour",
        "master_tour": "master_tour",
    }.get(legacy_code)


def _canonicalise_rows(bind) -> None:
    legacy_area_codes = {
        str(row[0]): str(row[1])
        for row in bind.execute(sa.text("SELECT id, code FROM seva_area")).all()
    }
    legacy_event_type_codes = {
        str(row[0]): str(row[1])
        for row in bind.execute(sa.text("SELECT id, code FROM event_type")).all()
    }

    legacy_default_ids = {
        area_id for area_id, code in legacy_area_codes.items() if code.upper().endswith(".DEFAULT")
    }
    event_type_rows = (
        bind.execute(sa.text("SELECT id, name FROM event_type ORDER BY id")).mappings().all()
    )
    for row in event_type_rows:
        bind.execute(
            sa.text("UPDATE event_type SET code = :code WHERE id = :id"),
            {"code": f"__canonical_event_type_{row['id']}", "id": row["id"]},
        )

    reserved_event_type_codes: dict[str, str] = {}
    reserved_event_type_used: set[str] = set()
    for row in event_type_rows:
        reserved_code = _reserved_event_type_code(legacy_event_type_codes.get(str(row["id"]), ""))
        if reserved_code is not None and reserved_code not in reserved_event_type_used:
            reserved_event_type_codes[str(row["id"])] = reserved_code
            reserved_event_type_used.add(reserved_code)

    event_type_codes: dict[str, str] = {}
    event_type_used = set(reserved_event_type_used)
    for row in event_type_rows:
        code = reserved_event_type_codes.get(str(row["id"]))
        if code is None:
            code = _reference_for_name(str(row["name"]), None, event_type_used)
        else:
            event_type_used.add(code)
        bind.execute(
            sa.text("UPDATE event_type SET code = :code WHERE id = :id"),
            {"code": code, "id": row["id"]},
        )
        event_type_codes[str(row["id"])] = code

    area_rows = (
        bind.execute(
            sa.text(
                "SELECT id, parent_centre_id, parent_id, event_type_id, name, depth "
                "FROM seva_area ORDER BY parent_centre_id, depth, sort_order, id"
            )
        )
        .mappings()
        .all()
    )
    for row in area_rows:
        bind.execute(
            sa.text("UPDATE seva_area SET code = :code WHERE id = :id"),
            {"code": f"__canonical_seva_area_{row['id']}", "id": row["id"]},
        )

    area_codes: dict[str, str] = {}
    used_by_centre: defaultdict[str, set[str]] = defaultdict(set)
    for row in area_rows:
        parent_code = area_codes.get(str(row["parent_id"]))
        if parent_code is None:
            parent_code = event_type_codes.get(str(row["event_type_id"]))
        legacy_code = legacy_area_codes.get(str(row["id"]), "")
        legacy_segment = legacy_code.rsplit(".", 1)[-1]
        name = str(row["name"]).strip()
        if legacy_segment and name.casefold() == legacy_segment.casefold() and name.isupper():
            name = "Unlabelled category" if row["depth"] == 0 else "Unlabelled area"
        area_name = "default" if str(row["id"]) in legacy_default_ids else name
        code = _reference_for_name(
            area_name,
            parent_code,
            used_by_centre[row["parent_centre_id"]],
        )
        bind.execute(
            sa.text("UPDATE seva_area SET code = :code, name = :name WHERE id = :id"),
            {"code": code, "name": name, "id": row["id"]},
        )
        area_codes[str(row["id"])] = code

    bind.execute(sa.text("DELETE FROM legacy_configuration_code"))


def _restore_sqlite_updated_at_triggers(*, strict: bool) -> None:
    updated_at_module = import_module("app.alembic.versions.0049_updated_at_authority")
    for table in ("event_type", "seva_area"):
        op.execute(f'DROP TRIGGER IF EXISTS "trg_{table}_updated_at"')
        op.execute(f'DROP TRIGGER IF EXISTS "trg_{table}_updated_at_not_null"')
        op.execute(updated_at_module._sqlite_null_trigger(table))
        op.execute(updated_at_module._sqlite_trigger(table, strict=strict))


def upgrade() -> None:
    bind = op.get_bind()
    sqlite = bind.dialect.name == "sqlite"
    trigger_module = None
    foreign_keys_enabled = True
    if sqlite:
        trigger_module = import_module("app.alembic.versions.0092_sevadar_operational_placement")
        trigger_module._drop_triggers(bind)
        foreign_keys_enabled = bool(bind.exec_driver_sql("PRAGMA foreign_keys").scalar())
        bind.exec_driver_sql("PRAGMA foreign_keys = OFF")
    try:
        if sqlite:
            with op.batch_alter_table("event_type", recreate="always") as batch:
                batch.alter_column(
                    "code",
                    existing_type=sa.String(length=20),
                    type_=sa.String(length=_MAX_REFERENCE_LENGTH),
                )
            with op.batch_alter_table("seva_area", recreate="always") as batch:
                batch.alter_column(
                    "code",
                    existing_type=sa.String(length=30),
                    type_=sa.String(length=_MAX_REFERENCE_LENGTH),
                )
        else:
            op.alter_column(
                "event_type",
                "code",
                existing_type=sa.String(length=20),
                type_=sa.String(length=_MAX_REFERENCE_LENGTH),
            )
            op.alter_column(
                "seva_area",
                "code",
                existing_type=sa.String(length=30),
                type_=sa.String(length=_MAX_REFERENCE_LENGTH),
            )
        _canonicalise_rows(bind)
    finally:
        if sqlite:
            bind.exec_driver_sql(f"PRAGMA foreign_keys = {1 if foreign_keys_enabled else 0}")
            _restore_sqlite_updated_at_triggers(strict=True)
            assert trigger_module is not None
            trigger_module._create_sqlite_triggers()


def downgrade() -> None:
    bind = op.get_bind()
    sqlite = bind.dialect.name == "sqlite"
    for table in ("event_type", "seva_area"):
        too_long = bind.execute(
            sa.text(f"SELECT 1 FROM {table} WHERE length(code) > :max_length LIMIT 1"),
            {"max_length": 30 if table == "seva_area" else 20},
        ).first()
        if too_long is not None:
            raise RuntimeError(f"Cannot downgrade {table} references longer than the legacy limit")

    trigger_module = None
    foreign_keys_enabled = True
    if sqlite:
        trigger_module = import_module("app.alembic.versions.0092_sevadar_operational_placement")
        trigger_module._drop_triggers(bind)
        foreign_keys_enabled = bool(bind.exec_driver_sql("PRAGMA foreign_keys").scalar())
        bind.exec_driver_sql("PRAGMA foreign_keys = OFF")
    try:
        if sqlite:
            with op.batch_alter_table("seva_area", recreate="always") as batch:
                batch.alter_column(
                    "code",
                    existing_type=sa.String(length=_MAX_REFERENCE_LENGTH),
                    type_=sa.String(length=30),
                )
            with op.batch_alter_table("event_type", recreate="always") as batch:
                batch.alter_column(
                    "code",
                    existing_type=sa.String(length=_MAX_REFERENCE_LENGTH),
                    type_=sa.String(length=20),
                )
        else:
            op.alter_column(
                "seva_area",
                "code",
                existing_type=sa.String(length=_MAX_REFERENCE_LENGTH),
                type_=sa.String(length=30),
            )
            op.alter_column(
                "event_type",
                "code",
                existing_type=sa.String(length=_MAX_REFERENCE_LENGTH),
                type_=sa.String(length=20),
            )
    finally:
        if sqlite:
            bind.exec_driver_sql(f"PRAGMA foreign_keys = {1 if foreign_keys_enabled else 0}")
            _restore_sqlite_updated_at_triggers(strict=False)
            assert trigger_module is not None
            trigger_module._create_sqlite_triggers()
