"""Restore canonical centre codes and Melbourne satellite topology."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping

import sqlalchemy as sa
from alembic import op

from app.core.time import utc_now
from app.models.base import new_uuid

revision = "0131_canonical_centre_codes"
down_revision = "0130_database_centre"
branch_labels = None
depends_on = None

CANONICAL_CODES_BY_NAME = {
    "Sydney": "SYD",
    "Melbourne": "MEL",
    "Darwin": "DRW",
    "Launceston": "LST",
    "Hobart": "HBA",
    "Adelaide": "ADL",
}
SATELLITE_PARENT_NAMES = {
    "Launceston": "Melbourne",
    "Hobart": "Melbourne",
}
OLD_CODE_PATTERN = re.compile(r"L[0-9]+")
AUDIT_ACTION = "centre.reconcile.0131"


def _table(name: str, columns: Mapping[str, sa.types.TypeEngine]) -> sa.TableClause:
    return sa.table(
        name, *(sa.column(column, column_type) for column, column_type in columns.items())
    )


def _audit_table() -> sa.TableClause:
    return _table(
        "audit_log",
        {
            "id": sa.String(),
            "created_by": sa.String(),
            "created_at": sa.DateTime(),
            "updated_by": sa.String(),
            "updated_at": sa.DateTime(),
            "entity_type": sa.String(),
            "entity_id": sa.String(),
            "centre_id": sa.String(),
            "action": sa.String(),
            "event_class": sa.String(),
            "source": sa.String(),
            "schema_version": sa.Integer(),
            "field": sa.String(),
            "old_value": sa.String(),
            "new_value": sa.String(),
            "reason": sa.String(),
            "redaction_policy": sa.String(),
        },
    )


def _serialise(value: object) -> str | None:
    if value is None:
        return None
    return json.dumps(value, sort_keys=True)


def _record_change(
    bind,
    centre_id: str,
    *,
    field: str,
    old_value: object,
    new_value: object,
    reason: str,
) -> None:
    now = utc_now()
    bind.execute(
        sa.insert(_audit_table()).values(
            id=new_uuid(),
            created_by="system",
            created_at=now,
            updated_by="system",
            updated_at=now,
            entity_type="centre",
            entity_id=centre_id,
            centre_id=centre_id,
            action=AUDIT_ACTION,
            event_class="SYSTEM_IMPORT",
            source="SYSTEM",
            schema_version=1,
            field=field,
            old_value=_serialise(old_value),
            new_value=_serialise(new_value),
            reason=reason,
            redaction_policy="security-v2",
        )
    )


def _centre_rows(bind) -> list[dict[str, object]]:
    return [
        dict(row)
        for row in bind.execute(
            sa.text(
                "SELECT id, name, code, "
                "COALESCE(hierarchy_role, centre_type) AS hierarchy_role, "
                "parent_centre_id, topology_version "
                "FROM centre ORDER BY id"
            )
        ).mappings()
    ]


def _preflight_dependencies(bind, centre: dict[str, object]) -> None:
    centre_id = str(centre["id"])
    old_code = str(centre["code"])
    checks = (
        (
            "identifier_namespace",
            "SELECT 1 FROM identifier_namespace WHERE centre_id = :centre_id LIMIT 1",
            "identifier namespace rows",
        ),
        (
            "external_identifier_alias",
            "SELECT 1 FROM external_identifier_alias "
            "WHERE identifier_type = 'human_ref' AND valid_to IS NULL "
            "AND site_scope = :centre_id LIMIT 1",
            "active HUMAN_REF aliases",
        ),
        (
            "hosted_guest_profile",
            "SELECT 1 FROM hosted_guest_profile "
            "WHERE home_centre_id = :centre_id OR home_centre_code = :old_code LIMIT 1",
            "hosted guest rows",
        ),
        (
            "external_identifier_alias",
            "SELECT 1 FROM external_identifier_alias "
            "WHERE identifier_type = 'home_sevadar' AND valid_to IS NULL "
            "AND namespace = :old_code LIMIT 1",
            "active HOME_SEVADAR aliases",
        ),
    )
    for _, statement, description in checks:
        if bind.execute(sa.text(statement), {"centre_id": centre_id, "old_code": old_code}).first():
            raise RuntimeError(f"0131 cannot rename {centre['name']!r}: {description} exist")


def _preflight_codes(bind, centres: list[dict[str, object]]) -> None:
    centre_ids = {str(centre["id"]) for centre in centres}
    for centre in centres:
        target_code = CANONICAL_CODES_BY_NAME[str(centre["name"])]
        collision = bind.execute(
            sa.text("SELECT id, name FROM centre WHERE code = :code AND id <> :centre_id"),
            {"code": target_code, "centre_id": centre["id"]},
        ).first()
        if collision:
            raise RuntimeError(
                f"0131 cannot assign {target_code!r}: already used by {collision[1]!r}"
            )
        _preflight_dependencies(bind, centre)
    if len(centre_ids) != len(centres):
        raise RuntimeError("0131 found duplicate centre identifiers")


def _resolve_satellite_pairs(
    bind, rows: list[dict[str, object]]
) -> list[tuple[dict[str, object], dict[str, object]]]:
    by_name: dict[str, list[dict[str, object]]] = {}
    for row in rows:
        by_name.setdefault(str(row["name"]), []).append(row)
    pairs: list[tuple[dict[str, object], dict[str, object]]] = []
    for satellite_name, parent_name in SATELLITE_PARENT_NAMES.items():
        satellites = by_name.get(satellite_name, [])
        parents = by_name.get(parent_name, [])
        if not satellites:
            # Satellite absent from this database — nothing to link.
            continue
        if len(satellites) != 1 or len(parents) != 1:
            raise RuntimeError(
                f"0131 requires exactly one {satellite_name!r} and {parent_name!r} centre"
            )
        pairs.append((satellites[0], parents[0]))
    return pairs


def _apply_topology(bind, satellite: dict[str, object], parent: dict[str, object]) -> None:
    if satellite["hierarchy_role"] == "SATELLITE" and satellite["parent_centre_id"] == parent["id"]:
        return
    if satellite["hierarchy_role"] != "PARENT" or satellite["parent_centre_id"] is not None:
        raise RuntimeError(f"0131 cannot apply topology to {satellite['name']!r}")
    child_count = bind.execute(
        sa.text("SELECT COUNT(*) FROM centre WHERE parent_centre_id = :centre_id"),
        {"centre_id": satellite["id"]},
    ).scalar_one()
    if child_count:
        raise RuntimeError(f"0131 cannot re-parent {satellite['name']!r} with existing children")
    old_version = int(str(satellite["topology_version"]))
    new_version = old_version + 1
    bind.execute(
        sa.text(
            "UPDATE centre SET hierarchy_role = 'SATELLITE', parent_centre_id = :parent_id, "
            "topology_version = :topology_version, updated_by = 'system', "
            "updated_at = CURRENT_TIMESTAMP WHERE id = :centre_id"
        ),
        {
            "parent_id": parent["id"],
            "topology_version": new_version,
            "centre_id": satellite["id"],
        },
    )
    _record_change(
        bind,
        str(satellite["id"]),
        field="hierarchy_role",
        old_value="PARENT",
        new_value="SATELLITE",
        reason=f"Assigned {parent['name']} as the satellite parent.",
    )
    _record_change(
        bind,
        str(satellite["id"]),
        field="parent_centre_id",
        old_value=None,
        new_value=parent["id"],
        reason=f"Assigned {parent['name']} as the satellite parent.",
    )
    _record_change(
        bind,
        str(satellite["id"]),
        field="topology_version",
        old_value=old_version,
        new_value=new_version,
        reason="Invalidated cached centre topology after repair.",
    )


def upgrade() -> None:
    bind = op.get_bind()
    rows = _centre_rows(bind)
    affected = [
        row
        for row in rows
        if OLD_CODE_PATTERN.fullmatch(str(row["code"]))
        and str(row["name"]) in CANONICAL_CODES_BY_NAME
    ]
    _preflight_codes(bind, affected)
    pairs = _resolve_satellite_pairs(bind, rows)

    for centre in affected:
        old_code = str(centre["code"])
        new_code = CANONICAL_CODES_BY_NAME[str(centre["name"])]
        if old_code == new_code:
            continue
        bind.execute(
            sa.text(
                "UPDATE centre SET code = :new_code, updated_by = 'system', "
                "updated_at = CURRENT_TIMESTAMP WHERE id = :centre_id"
            ),
            {"new_code": new_code, "centre_id": centre["id"]},
        )
        _record_change(
            bind,
            str(centre["id"]),
            field="code",
            old_value=old_code,
            new_value=new_code,
            reason="Restored canonical centre code before identifier allocation.",
        )

    for satellite, parent in pairs:
        _apply_topology(bind, satellite, parent)


def _audit_changes(bind) -> list[dict[str, object]]:
    rows = bind.execute(
        sa.text(
            "SELECT entity_id, field, old_value, new_value FROM audit_log "
            "WHERE action = :action ORDER BY created_at, id"
        ),
        {"action": AUDIT_ACTION},
    ).mappings()
    return [dict(row) for row in rows]


def downgrade() -> None:
    bind = op.get_bind()
    changes = _audit_changes(bind)
    if not changes:
        return
    changed_centres = {str(change["entity_id"]) for change in changes}
    for centre_id in changed_centres:
        if (
            bind.execute(
                sa.text("SELECT 1 FROM identifier_namespace WHERE centre_id = :centre_id LIMIT 1"),
                {"centre_id": centre_id},
            ).first()
            or bind.execute(
                sa.text(
                    "SELECT 1 FROM external_identifier_alias "
                    "WHERE identifier_type = 'human_ref' AND valid_to IS NULL "
                    "AND site_scope = :centre_id LIMIT 1"
                ),
                {"centre_id": centre_id},
            ).first()
        ):
            raise RuntimeError(
                "0131 downgrade is unsafe after HUMAN_REF allocation; remove identifiers first"
            )

    grouped: dict[str, dict[str, dict[str, object]]] = {}
    for change in changes:
        grouped.setdefault(str(change["entity_id"]), {})[str(change["field"])] = change
    for centre_id, fields in grouped.items():
        current = (
            bind.execute(
                sa.text(
                    "SELECT code, hierarchy_role, parent_centre_id, topology_version "
                    "FROM centre WHERE id = :centre_id"
                ),
                {"centre_id": centre_id},
            )
            .mappings()
            .first()
        )
        if current is None:
            raise RuntimeError(f"0131 downgrade cannot find centre {centre_id}")
        updates: dict[str, object] = {}
        for field, change in fields.items():
            expected = json.loads(change["new_value"]) if change["new_value"] is not None else None
            if current[field] != expected:
                raise RuntimeError(
                    f"0131 downgrade found unexpected current value for {centre_id}.{field}"
                )
            updates[field] = (
                json.loads(change["old_value"]) if change["old_value"] is not None else None
            )
        if updates:
            assignments = ", ".join(f"{field} = :{field}" for field in updates)
            updates.update({"centre_id": centre_id})
            bind.execute(
                sa.text(
                    f"UPDATE centre SET {assignments}, updated_by = 'system', "
                    "updated_at = CURRENT_TIMESTAMP WHERE id = :centre_id"
                ),
                updates,
            )
