"""People, addresses, families and family-membership migration stage."""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from typing import Any

from sqlmodel import Session

from app.legacy_migration.context import MigrationContext
from app.legacy_migration.ledger import LedgerEntry
from app.legacy_migration.mappings import MappingBundle, MappingError
from app.legacy_migration.types import Disposition, MigrationIssue, RunStatus, SourceRef, StageResult
from app.models.family import Family, FamilySangat
from app.models.sangat import ContactPreference, Sangat, SangatAddress


def _mapped_fields(bundle: MappingBundle, table: str, row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        mapping.target_column: row[column]
        for column, mapping in bundle.fields[table].items()
        if mapping.action == "migrate" and mapping.target_column is not None
    }


def _record(
    context: MigrationContext,
    source: SourceRef,
    disposition: Disposition,
    *,
    target: str | None = None,
    archive: str | None = None,
    reason: str = "",
) -> None:
    if context.ledger is not None:
        context.ledger.add_entry(
            LedgerEntry(source, disposition, target_ref=target, archive_ref=archive, reason=reason)
        )


def _issue(
    context: MigrationContext,
    kind: str,
    source: SourceRef,
    summary: str,
    *,
    record: bool = True,
) -> str:
    issue = MigrationIssue(kind, source, summary)
    context.add_issue(issue)
    if record:
        _record(context, source, Disposition.QUARANTINED, reason=summary)
    return issue.issue_id


def _rows(connection: sqlite3.Connection, table: str, order: str) -> list[sqlite3.Row]:
    return list(connection.execute(f'SELECT * FROM "{table}" ORDER BY {order} ASC'))


def _centre_ids(context: MigrationContext, source: sqlite3.Connection) -> set[int | str]:
    del context
    return {row[0] for row in source.execute('SELECT "centre_id" FROM "configmgmt_centre"')}


def _state_and_address(address: Mapping[str, Any] | None) -> dict[str, Any]:
    if not address:
        return {}
    return {
        "street_address": address.get("street_address"),
        "suburb": address.get("suburb"),
        "state": address.get("state_id"),
        "postcode": address.get("pin"),
    }


def migrate_people(context: MigrationContext, source: sqlite3.Connection) -> StageResult:
    """Import people and family data in one transaction after references."""
    session: Session = context.target_session
    issues: list[str] = []
    processed = 0
    try:
        bundle = MappingBundle.load()
        centres = _centre_ids(context, source)
        address_rows = {
            row["address_id"]: dict(row)
            for row in _rows(source, "configmgmt_address", '"address_id"')
        }
        person_rows = _rows(source, "sangat_person", '"id"')
        imported_people: set[Any] = set()
        with session.begin():
            for row in person_rows:
                values = dict(row)
                source_id = values["id"]
                source_ref = SourceRef.from_row("sangat_person", source_id, values)
                target_id = str(context.target_id("sangat_person", source_id))
                centre_id = values.get("centre_id")
                if centre_id not in centres:
                    issues.append(_issue(context, "PERSON_CENTRE_UNRESOLVED", source_ref, "source centre is not present in the reference projection"))
                    continue
                try:
                    mapped = _mapped_fields(bundle, "sangat_person", values)
                    mapped["id"] = target_id
                    mapped["centre_id"] = str(context.target_id("configmgmt_centre", centre_id))
                    for source_column, target_column, target_table in (
                        ("gender_id", "gender", "sangat"),
                        ("title_id", "title", "sangat"),
                        ("status_id", "status", "sangat"),
                    ):
                        value = values.get(source_column)
                        if value is not None:
                            mapped[target_column] = bundle.code(
                                target_column.title(),
                                str(value),
                                target_table,
                                target_column,
                            )
                    if mapped.get("contact_preference") is None:
                        mapped.pop("contact_preference", None)
                    session.add(Sangat(**mapped))
                    imported_people.add(source_id)
                    _record(context, source_ref, Disposition.MIGRATE, target=target_id)
                    processed += 1
                except (MappingError, TypeError, ValueError) as error:
                    issues.append(_issue(context, "PERSON_MAPPING_INVALID", source_ref, str(error)))
                    continue

                address = address_rows.get(values.get("address_id"))
                if address is not None:
                    address_id = f"{values['address_id']}:{source_id}"
                    target_address_id = str(context.target_id("sangat_address", address_id))
                    try:
                        session.add(
                            SangatAddress(
                                id=target_address_id,
                                sangat_id=target_id,
                                address_type="HOME",
                                country="Australia",
                                is_primary=True,
                                **_state_and_address(address),
                            )
                        )
                    except (TypeError, ValueError) as error:
                        issues.append(_issue(context, "PERSON_ADDRESS_INVALID", source_ref, str(error)))

            family_rows = _rows(source, "sangat_family", '"family_id"')
            member_rows = _rows(source, "sangat_family_member", '"family_id", "sangat_member_id", "id"')
            members_by_family: dict[Any, list[sqlite3.Row]] = {}
            for member in member_rows:
                members_by_family.setdefault(member["family_id"], []).append(member)

            for row in family_rows:
                values = dict(row)
                family_source_id = values["family_id"]
                source_ref = SourceRef.from_row("sangat_family", family_source_id, values)
                family_id = str(context.target_id("sangat_family", family_source_id))
                member_values = members_by_family.get(family_source_id, [])
                member_centres = {
                    person["centre_id"]
                    for member in member_values
                    for person in person_rows
                    if person["id"] == member["sangat_member_id"]
                }
                resolved_centre = next(iter(member_centres)) if len(member_centres) == 1 else None
                unresolved = resolved_centre not in centres if resolved_centre is not None else True
                mapped = _mapped_fields(bundle, "sangat_family", values)
                mapped.update({"id": family_id, "centre_id": None if unresolved else str(context.target_id("configmgmt_centre", resolved_centre))})
                address = address_rows.get(values.get("address_id"))
                mapped.update(_state_and_address(address))
                try:
                    session.add(Family(**mapped))
                    _record(context, source_ref, Disposition.MIGRATE, target=family_id)
                    processed += 1
                except (TypeError, ValueError) as error:
                    issues.append(
                        _issue(context, "FAMILY_MAPPING_INVALID", source_ref, str(error), record=False)
                    )
                    unresolved = True
                phone_tree = values.get("family_phonetree_form")
                if phone_tree:
                    context.media_references.setdefault("family_phone_tree", []).append(
                        {"source_table": "sangat_family", "source_primary_key": family_source_id, "relative_path": phone_tree}
                    )
                if unresolved:
                    issues.append(
                        _issue(
                            context,
                            "FAMILY_CENTRE_UNRESOLVED",
                            source_ref,
                            "family centre requires a reviewed mapping",
                            record=False,
                        )
                    )

                for member in member_values:
                    member_values_dict = dict(member)
                    member_ref = SourceRef.from_row("sangat_family_member", member["id"], member_values_dict)
                    member_id = str(context.target_id("sangat_family_member", member["id"]))
                    sangat_id = member["sangat_member_id"]
                    if unresolved or sangat_id not in imported_people:
                        reason = "family centre is unresolved" if unresolved else "member person is quarantined"
                        issues.append(_issue(context, "FAMILY_MEMBER_DEPENDENCY", member_ref, reason))
                        continue
                    try:
                        session.add(
                            FamilySangat(
                                id=member_id,
                                family_id=family_id,
                                sangat_id=str(context.target_id("sangat_person", sangat_id)),
                            )
                        )
                        _record(context, member_ref, Disposition.MIGRATE, target=member_id)
                        processed += 1
                    except (TypeError, ValueError) as error:
                        issues.append(_issue(context, "FAMILY_MEMBER_MAPPING_INVALID", member_ref, str(error)))
        status = RunStatus.BLOCKED if issues else RunStatus.SUCCEEDED
        return StageResult("people", status, processed, tuple(issues))
    except Exception as error:
        session.rollback()
        return StageResult("people", RunStatus.FAILED, processed, tuple(issues), str(error))


run_people_stage = migrate_people

__all__ = ["migrate_people", "run_people_stage"]
