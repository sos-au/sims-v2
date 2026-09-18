"""Reference-data stage for centres, code catalogues and suburbs."""

import json
import sqlite3
from collections.abc import Iterator, Mapping
from datetime import date
from typing import Any

from sqlmodel import Session, select

from app.legacy_migration.context import MigrationContext, source_to_target_id
from app.legacy_migration.ledger import LedgerEntry
from app.legacy_migration.mappings import MappingBundle, MappingError
from app.legacy_migration.types import (
    Disposition,
    MigrationIssue,
    RunStatus,
    SourceRef,
    StageResult,
)
from app.models.audit_log import AuditLog
from app.models.centre import AustralianState, Centre, CentreHierarchyRole
from app.models.legacy_configuration import LegacyConfigurationCode
from app.models.suburb import Suburb
from app.services.centre_codes import SATELLITE_PARENT_NAMES, allocate_centre_code

_STATE_TIMEZONES = {
    "VIC": "Australia/Melbourne",
    "NSW": "Australia/Sydney",
    "ACT": "Australia/Sydney",
    "QLD": "Australia/Brisbane",
    "SA": "Australia/Adelaide",
    "WA": "Australia/Perth",
    "TAS": "Australia/Hobart",
    "NT": "Australia/Darwin",
}


def _centre_state_timezone(
    source: sqlite3.Connection, address_id: Any
) -> tuple[AustralianState, str]:
    row = source.execute(
        'SELECT "state_id" FROM "configmgmt_address" WHERE "address_id" = ?',
        (address_id,),
    ).fetchone()
    state = str(row[0]).strip().upper() if row is not None else ""
    timezone = _STATE_TIMEZONES.get(state)
    if timezone is None:
        raise ValueError(f"centre address has no configured IANA timezone: {state or 'missing'}")
    return AustralianState(state), timezone


def _bundle(context: MigrationContext) -> MappingBundle:
    return context.mapping_bundle or MappingBundle.load()


def _mapped_fields(bundle: MappingBundle, table: str, row: Mapping[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for column, mapping in bundle.fields[table].items():
        if mapping.action == "migrate" and mapping.target_column is not None:
            result[mapping.target_column] = row[column]
    return result


def _record(
    context: MigrationContext,
    source: SourceRef,
    disposition: Disposition,
    *,
    target: str | None = None,
    archive: str | None = None,
    reason: str = "",
) -> None:
    ledger = context.ledger
    if ledger is not None:
        ledger.add_entry(
            LedgerEntry(
                source,
                disposition,
                target_ref=target,
                archive_ref=archive,
                reason=reason,
            )
        )


def _issue(context: MigrationContext, kind: str, source: SourceRef, summary: str) -> str:
    issue = MigrationIssue(kind, source, summary)
    context.add_issue(issue)
    _record(context, source, Disposition.QUARANTINED, reason=summary)
    return issue.issue_id


def _audit_centre_field(
    session: Session,
    centre: Centre,
    *,
    field: str,
    old_value: object,
    new_value: object,
    action: str,
    reason: str,
) -> None:
    def serialise(value: object) -> str | None:
        if value is None:
            return None
        return json.dumps(getattr(value, "value", value), sort_keys=True)

    session.add(
        AuditLog(
            created_by="system",
            updated_by="system",
            entity_type="centre",
            entity_id=centre.id,
            centre_id=centre.id,
            action=action,
            event_class="SYSTEM_IMPORT",
            source="SYSTEM",
            field=field,
            old_value=serialise(old_value),
            new_value=serialise(new_value),
            reason=reason,
            redaction_policy="security-v2",
        )
    )


def _rows(
    connection: sqlite3.Connection,
    table: str,
    order: str,
    *,
    batch_size: int = 256,
) -> Iterator[sqlite3.Row]:
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    cursor = connection.execute(f'SELECT * FROM "{table}" ORDER BY {order} ASC')
    while batch := cursor.fetchmany(batch_size):
        yield from batch


def migrate_reference(
    context: MigrationContext,
    source: sqlite3.Connection,
    *,
    batch_size: int = 256,
) -> StageResult:
    """Import reference rows in one transaction, before people or families."""
    session: Session = context.target_session
    issues: list[str] = []
    processed = 0
    try:
        bundle = _bundle(context)
        centres_by_name: dict[str, list[Centre]] = {}
        with session.begin():
            used_codes = {str(code) for code in session.exec(select(Centre.code)).all()}
            for row in _rows(source, "configmgmt_centre", '"centre_id"', batch_size=batch_size):
                values = dict(row)
                source_ref = SourceRef.from_row("configmgmt_centre", values["centre_id"], values)
                try:
                    mapped = _mapped_fields(bundle, "configmgmt_centre", values)
                    centre_name = str(mapped["name"])
                    state, timezone = _centre_state_timezone(source, values["centre_address_id"])
                    mapped.update(
                        {
                            "state": state,
                            "timezone": timezone,
                            "hierarchy_role": CentreHierarchyRole.PARENT,
                            "parent_centre_id": None,
                        }
                    )
                    target_id = str(
                        source_to_target_id(
                            context.source_system, "configmgmt_centre", values["centre_id"]
                        )
                    )
                    mapped.update(
                        {
                            "id": target_id,
                            "code": allocate_centre_code(centre_name, used_codes),
                        }
                    )
                    centre = Centre(**mapped)
                    session.add(centre)
                    session.flush()
                    centres_by_name.setdefault(centre_name, []).append(centre)
                    _audit_centre_field(
                        session,
                        centre,
                        field="code",
                        old_value=None,
                        new_value=centre.code,
                        action="centre.create.system",
                        reason="Canonical code assigned during reference migration.",
                    )
                    _audit_centre_field(
                        session,
                        centre,
                        field="hierarchy_role",
                        old_value=None,
                        new_value=centre.hierarchy_role,
                        action="centre.create.system",
                        reason="Initial parent topology assigned during reference migration.",
                    )
                    context.target_id("configmgmt_centre", values["centre_id"])
                    _record(context, source_ref, Disposition.MIGRATE, target=target_id)
                    processed += 1
                except (MappingError, TypeError, ValueError) as error:
                    issues.append(_issue(context, "CENTRE_MAPPING_INVALID", source_ref, str(error)))

            for satellite_name, parent_name in SATELLITE_PARENT_NAMES.items():
                satellite_rows = centres_by_name.get(satellite_name, [])
                parent_rows = centres_by_name.get(parent_name, [])
                if not satellite_rows and not parent_rows:
                    continue
                if len(satellite_rows) != 1 or len(parent_rows) != 1:
                    raise ValueError(
                        f"Satellite topology requires exactly one {satellite_name!r} "
                        f"and {parent_name!r} centre"
                    )
                satellite = satellite_rows[0]
                parent = parent_rows[0]
                if (
                    satellite.hierarchy_role == CentreHierarchyRole.SATELLITE
                    and satellite.parent_centre_id == parent.id
                ):
                    continue
                if (
                    satellite.hierarchy_role != CentreHierarchyRole.PARENT
                    or satellite.parent_centre_id is not None
                ):
                    raise ValueError(f"Cannot apply satellite topology to {satellite.name!r}")
                old_version = satellite.topology_version
                satellite.hierarchy_role = CentreHierarchyRole.SATELLITE
                satellite.parent_centre_id = parent.id
                satellite.topology_version += 1
                session.add(satellite)
                session.flush()
                _audit_centre_field(
                    session,
                    satellite,
                    field="hierarchy_role",
                    old_value=CentreHierarchyRole.PARENT,
                    new_value=satellite.hierarchy_role,
                    action="centre.topology.system",
                    reason=f"Assigned {parent.name} as the satellite parent.",
                )
                _audit_centre_field(
                    session,
                    satellite,
                    field="parent_centre_id",
                    old_value=None,
                    new_value=parent.id,
                    action="centre.topology.system",
                    reason=f"Assigned {parent.name} as the satellite parent.",
                )
                _audit_centre_field(
                    session,
                    satellite,
                    field="topology_version",
                    old_value=old_version,
                    new_value=satellite.topology_version,
                    action="centre.topology.system",
                    reason="Invalidated cached centre topology after repair.",
                )
            for row in _rows(
                source,
                "configmgmt_codes",
                '"field_name", "sequence", "field_value"',
                batch_size=batch_size,
            ):
                values = dict(row)
                source_ref = SourceRef.from_row("configmgmt_codes", values["field_value"], values)
                target_id = str(context.target_id("configmgmt_codes", values["field_value"]))
                try:
                    mapped = _mapped_fields(bundle, "configmgmt_codes", values)
                    if isinstance(mapped.get("effective_date"), str):
                        mapped["effective_date"] = date.fromisoformat(mapped["effective_date"])
                    mapped["id"] = target_id
                    session.add(LegacyConfigurationCode(**mapped))
                    if str(values["field_name"]).casefold() != "event type":
                        _record(context, source_ref, Disposition.MIGRATE, target=target_id)
                    processed += 1
                except (MappingError, TypeError, ValueError) as error:
                    if str(values["field_name"]).casefold() == "event type":
                        context.add_issue(
                            MigrationIssue(
                                "EVENT_TYPE_MAPPING_INVALID",
                                source_ref,
                                str(error),
                            )
                        )
                    else:
                        issues.append(
                            _issue(context, "CODE_MAPPING_INVALID", source_ref, str(error))
                        )

            seen_suburbs: set[tuple[str, str]] = set()
            for row in _rows(source, "configmgmt_address", '"address_id"', batch_size=batch_size):
                values = dict(row)
                source_ref = SourceRef.from_row("configmgmt_address", values["address_id"], values)
                state = values.get("state_id")
                suburb = values.get("suburb")
                if not suburb or not state:
                    issues.append(
                        _issue(
                            context,
                            "SUBURB_MAPPING_INVALID",
                            source_ref,
                            "address requires both suburb and state for reference projection",
                        )
                    )
                    continue
                try:
                    canonical_state = AustralianState(str(state))
                except ValueError as error:
                    issues.append(_issue(context, "SUBURB_MAPPING_INVALID", source_ref, str(error)))
                    continue
                key = (str(suburb), canonical_state.value)
                if key not in seen_suburbs:
                    try:
                        suburb_id = str(
                            context.target_id("configmgmt_address", values["address_id"])
                        )
                        session.add(
                            Suburb(
                                id=suburb_id,
                                name=str(suburb),
                                state=canonical_state,
                                postcode=values.get("pin"),
                            )
                        )
                        seen_suburbs.add(key)
                    except (TypeError, ValueError) as error:
                        issues.append(
                            _issue(context, "SUBURB_MAPPING_INVALID", source_ref, str(error))
                        )
                        continue
                _record(
                    context,
                    source_ref,
                    Disposition.TRANSFORMED,
                    target=f"suburb:{key[0]}:{key[1]}",
                    archive=f"archive:configmgmt_address:{values['address_id']}",
                    reason="address is represented by person address projection",
                )
                processed += 1
        status = RunStatus.BLOCKED if issues else RunStatus.SUCCEEDED
        return StageResult("reference", status, processed, tuple(issues))
    except Exception as error:
        session.rollback()
        return StageResult("reference", RunStatus.FAILED, processed, tuple(issues), str(error))


run_reference_stage = migrate_reference

__all__ = ["migrate_reference", "run_reference_stage"]
