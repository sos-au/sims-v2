"""People, addresses, families and family-membership migration stage."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator, Mapping
from typing import Any

from sqlmodel import Session

from app.legacy_migration.context import MigrationContext
from app.legacy_migration.ledger import LedgerEntry
from app.legacy_migration.mappings import MappingBundle, MappingError
from app.legacy_migration.types import (
    Disposition,
    MigrationIssue,
    RunStatus,
    SourceRef,
    StageResult,
)
from app.models.centre import AustralianState
from app.models.family import Family, FamilySangat
from app.models.sangat import ContactPreference, Sangat, SangatAddress


def _mapped_fields(bundle: MappingBundle, table: str, row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        mapping.target_column: row[column]
        for column, mapping in bundle.fields[table].items()
        if mapping.action == "migrate" and mapping.target_column is not None
    }


def _text_or_empty(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _require_person_identity(mapped: dict[str, Any]) -> None:
    first_name = _text_or_empty(mapped.get("first_name"))
    if not first_name:
        raise MappingError("first name is required")
    # Same fallback as Alembic 0129_sangat_required_identity_fields.
    last_name = (
        _text_or_empty(mapped.get("last_name"))
        or _text_or_empty(mapped.get("middle_name"))
        or first_name
    )
    mapped["first_name"] = first_name
    mapped["last_name"] = last_name


def _contact_preference(value: Any) -> ContactPreference:
    if value is None:
        return ContactPreference.UNSPECIFIED
    if isinstance(value, bool):
        return ContactPreference.YES if value else ContactPreference.NO
    if isinstance(value, int) and value in {0, 1}:
        return ContactPreference.YES if value else ContactPreference.NO
    raise MappingError(f"invalid legacy contact preference: {value!r}")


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


def _family_members(
    connection: sqlite3.Connection,
    family_id: Any,
    *,
    batch_size: int,
) -> Iterator[sqlite3.Row]:
    cursor = connection.execute(
        'SELECT * FROM "sangat_family_member" WHERE "family_id" = ? '
        'ORDER BY "family_id", "sangat_member_id", "id" ASC',
        (family_id,),
    )
    while batch := cursor.fetchmany(batch_size):
        yield from batch


def _family_member_count(source: sqlite3.Connection, family_id: Any) -> int:
    return int(
        source.execute(
            'SELECT COUNT(*) FROM "sangat_family_member" WHERE "family_id" = ?',
            (family_id,),
        ).fetchone()[0]
    )


def _person_centre(source: sqlite3.Connection, person_id: Any) -> Any:
    row = source.execute(
        'SELECT "centre_id" FROM "sangat_person" WHERE "id" = ?', (person_id,)
    ).fetchone()
    return row["centre_id"] if row is not None else None


def _centre_ids(context: MigrationContext, source: sqlite3.Connection) -> dict[str, Any]:
    del source
    return {
        str(primary_key): primary_key
        for table, primary_key in context.source_to_target_ids
        if table == "configmgmt_centre"
    }


def _address_row(source: sqlite3.Connection, address_id: Any) -> dict[str, Any] | None:
    if address_id is None:
        return None
    row = source.execute(
        'SELECT * FROM "configmgmt_address" WHERE "address_id" = ?', (address_id,)
    ).fetchone()
    return dict(row) if row is not None else None


def _require_complete_address(address: Mapping[str, Any] | None) -> None:
    if address is not None and (not address.get("suburb") or not address.get("state_id")):
        raise MappingError("address requires both suburb and state for live projection")


def family_decision_issues(
    source: sqlite3.Connection,
    *,
    batch_size: int = 256,
    max_family_members: int = 10_000,
) -> tuple[MigrationIssue, ...]:
    centres = {str(row[0]) for row in source.execute('SELECT "centre_id" FROM "configmgmt_centre"')}
    issues: list[MigrationIssue] = []
    for row in _rows(source, "sangat_family", '"family_id"', batch_size=batch_size):
        values = dict(row)
        source_ref = SourceRef.from_row("sangat_family", values["family_id"], values)
        if _family_member_count(source, values["family_id"]) > max_family_members:
            issues.append(
                MigrationIssue(
                    "FAMILY_MEMBER_LIMIT",
                    source_ref,
                    f"family membership exceeds configured limit ({max_family_members})",
                )
            )
            continue
        family_members = tuple(_family_members(source, values["family_id"], batch_size=batch_size))
        member_centres = {
            str(centre)
            for member in family_members
            if (centre := _person_centre(source, member["sangat_member_id"])) is not None
        }
        resolved = next(iter(member_centres)) if len(member_centres) == 1 else None
        if resolved is None or resolved not in centres:
            refs = tuple(
                SourceRef.from_row("sangat_family_member", member["id"], dict(member))
                for member in family_members
            )
            issues.append(
                MigrationIssue(
                    "FAMILY_CENTRE_UNRESOLVED",
                    source_ref,
                    "family centre requires a reviewed mapping",
                    dependent_row_ids=tuple(ref.source_primary_key for ref in refs),
                    dependent_row_hashes=tuple(ref.source_row_hash for ref in refs),
                )
            )
    return tuple(issues)


def _address_fields(
    bundle: MappingBundle,
    address: Mapping[str, Any] | None,
    *,
    include_audit: bool = False,
) -> dict[str, Any]:
    if not address:
        return {}
    result: dict[str, Any] = {}
    for column, mapping in bundle.fields["configmgmt_address"].items():
        value = address.get(column)
        target_column = mapping.target_column
        if value is None:
            continue
        if (
            mapping.action == "migrate"
            and target_column is not None
            and (
                target_column in {"street_address", "suburb"}
                or include_audit
                and target_column in {"created_by", "updated_by"}
            )
        ):
            result[target_column] = value
        elif mapping.action != "transform":
            continue
        elif target_column is None:
            raise MappingError(f"missing target column for transform: {column}")
        elif mapping.transform == "legacy_address_country":
            if value != "AUS":
                raise MappingError(f"unknown legacy country code: {value}")
            result[target_column] = "Australia"
        elif mapping.transform == "legacy_address_state":
            result[target_column] = AustralianState(str(value))
        elif mapping.transform == "legacy_address_postcode":
            result[target_column] = str(value)
        else:
            raise MappingError(f"unsupported address transform: {mapping.transform}")
    return result


def migrate_people(
    context: MigrationContext,
    source: sqlite3.Connection,
    decisions: tuple[Mapping[str, Any], ...] = (),
    *,
    batch_size: int = 256,
    max_family_members: int = 10_000,
) -> StageResult:
    if decisions:
        context.decisions = tuple(decisions)
    session: Session = context.target_session
    issues: list[str] = []
    processed = 0
    try:
        bundle = context.mapping_bundle or MappingBundle.load()
        centres = _centre_ids(context, source)
        person_rows = _rows(source, "sangat_person", '"id"', batch_size=batch_size)
        imported_people: set[Any] = set()
        with session.begin():
            for row in person_rows:
                values = dict(row)
                source_id = values["id"]
                source_ref = SourceRef.from_row("sangat_person", source_id, values)
                phone_tree = values.get("phonetree_form")
                if phone_tree:
                    context.media_references.setdefault("person_phone_tree", []).append(
                        {
                            "source_table": "sangat_person",
                            "source_primary_key": source_id,
                            "source_row_hash": source_ref.source_row_hash,
                            "relative_path": phone_tree,
                        }
                    )
                target_id = str(context.target_id("sangat_person", source_id))
                centre_id = values.get("centre_id")
                centre_key = str(centre_id)
                if centre_key not in centres:
                    issues.append(
                        _issue(
                            context,
                            "PERSON_CENTRE_UNRESOLVED",
                            source_ref,
                            "source centre is not present in the reference projection",
                            record=False,
                        )
                    )
                    _record(
                        context,
                        source_ref,
                        Disposition.QUARANTINED,
                        reason="source centre is not present in the reference projection",
                    )
                    continue
                address = None
                try:
                    mapped = _mapped_fields(bundle, "sangat_person", values)
                    _require_person_identity(mapped)
                    mapped["id"] = target_id
                    mapped["centre_id"] = str(
                        context.target_id("configmgmt_centre", centres[centre_key])
                    )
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
                    mapped["contact_preference"] = _contact_preference(
                        values.get("contact_preference")
                    )
                    address_model = None
                    address = _address_row(source, values.get("address_id"))
                    _require_complete_address(address)
                    if address is not None:
                        address_id = f"{values['address_id']}:{source_id}"
                        address_model = SangatAddress(
                            id=str(context.target_id("sangat_address", address_id)),
                            sangat_id=target_id,
                            address_type="HOME",
                            is_primary=True,
                            **_address_fields(bundle, address, include_audit=True),
                        )
                    session.add(Sangat(**mapped))
                    if address_model is not None:
                        session.add(address_model)
                    imported_people.add(source_id)
                    _record(context, source_ref, Disposition.MIGRATE, target=target_id)
                    processed += 1
                except (MappingError, TypeError, ValueError) as error:
                    issue_kind = (
                        "PERSON_ADDRESS_INVALID"
                        if address is not None
                        else "PERSON_MAPPING_INVALID"
                    )
                    issues.append(_issue(context, issue_kind, source_ref, str(error), record=False))
                    _record(context, source_ref, Disposition.QUARANTINED, reason=str(error))
                    continue

            family_rows = _rows(source, "sangat_family", '"family_id"', batch_size=batch_size)

            for row in family_rows:
                values = dict(row)
                family_source_id = values["family_id"]
                source_ref = SourceRef.from_row("sangat_family", family_source_id, values)
                member_count = _family_member_count(source, family_source_id)
                if member_count > max_family_members:
                    limit_issue = MigrationIssue(
                        "FAMILY_MEMBER_LIMIT",
                        source_ref,
                        f"family membership exceeds configured limit ({max_family_members})",
                    )
                    context.add_issue(limit_issue)
                    issues.append(limit_issue.issue_id)
                    _record(
                        context, source_ref, Disposition.QUARANTINED, reason=limit_issue.summary
                    )
                    for member in _family_members(source, family_source_id, batch_size=batch_size):
                        member_ref = SourceRef.from_row(
                            "sangat_family_member", member["id"], dict(member)
                        )
                        _record(
                            context,
                            member_ref,
                            Disposition.QUARANTINED,
                            reason="family membership exceeds configured limit",
                        )
                    phone_tree = values.get("family_phonetree_form")
                    if phone_tree:
                        context.media_references.setdefault("family_phone_tree", []).append(
                            {
                                "source_table": "sangat_family",
                                "source_primary_key": family_source_id,
                                "source_row_hash": source_ref.source_row_hash,
                                "relative_path": phone_tree,
                            }
                        )
                    continue
                family_id = str(context.target_id("sangat_family", family_source_id))
                member_values = tuple(
                    _family_members(source, family_source_id, batch_size=batch_size)
                )
                dependent_refs = tuple(
                    SourceRef.from_row(
                        "sangat_family_member",
                        member["id"],
                        dict(member),
                    )
                    for member in member_values
                )
                member_centres = {
                    str(centre)
                    for member in member_values
                    if (centre := _person_centre(source, member["sangat_member_id"])) is not None
                }
                resolved_key = next(iter(member_centres)) if len(member_centres) == 1 else None
                resolved_centre = centres.get(resolved_key) if resolved_key is not None else None
                unresolved = resolved_key not in centres if resolved_key is not None else True
                issue = (
                    MigrationIssue(
                        "FAMILY_CENTRE_UNRESOLVED",
                        source_ref,
                        "family centre requires a reviewed mapping",
                        dependent_row_ids=tuple(ref.source_primary_key for ref in dependent_refs),
                        dependent_row_hashes=tuple(ref.source_row_hash for ref in dependent_refs),
                    )
                    if unresolved
                    else None
                )
                decision = next(
                    (
                        item
                        for item in (context.decisions or ())
                        if item.get("issue_id") == (issue.issue_id if issue else None)
                    ),
                    None,
                )
                resolution = decision.get("resolution") if decision else None
                if unresolved and resolution == "MIGRATE":
                    selected = decision.get("selected_centre_id")
                    selected_key = str(selected) if selected is not None else ""
                    if selected_key in centres:
                        resolved_key = selected_key
                        resolved_centre = centres[selected_key]
                        unresolved = False
                    else:
                        issues.append(
                            _issue(
                                context,
                                "FAMILY_CENTRE_DECISION_INVALID",
                                source_ref,
                                "reviewed centre is not in the source centre inventory",
                                record=False,
                            )
                        )
                archive_evidence_valid = (
                    decision is not None
                    and tuple(decision.get("dependent_row_ids", ()))
                    == tuple(ref.source_primary_key for ref in dependent_refs)
                    and tuple(decision.get("dependent_row_hashes", ()))
                    == tuple(ref.source_row_hash for ref in dependent_refs)
                )
                if resolution == "ARCHIVE" and not archive_evidence_valid:
                    issues.append(
                        _issue(
                            context,
                            "FAMILY_ARCHIVE_EVIDENCE_INVALID",
                            source_ref,
                            "archive decision must bind every current membership row",
                            record=False,
                        )
                    )
                    resolution = None
                archived = resolution == "ARCHIVE" and archive_evidence_valid
                mapping_failed = False
                if archived:
                    _record(
                        context,
                        source_ref,
                        Disposition.ARCHIVED_EXCEPTION,
                        archive=f"archive:sangat_family:{family_source_id}",
                        reason="reviewed family archive exception",
                    )
                else:
                    try:
                        mapped = _mapped_fields(bundle, "sangat_family", values)
                        mapped.update(
                            {
                                "id": family_id,
                                "centre_id": (
                                    None
                                    if unresolved
                                    else str(
                                        context.target_id("configmgmt_centre", resolved_centre)
                                    )
                                ),
                            }
                        )
                        address = _address_row(source, values.get("address_id"))
                        _require_complete_address(address)
                        mapped.update(_address_fields(bundle, address))
                    except (MappingError, TypeError, ValueError) as error:
                        issues.append(
                            _issue(
                                context,
                                "FAMILY_MAPPING_INVALID",
                                source_ref,
                                str(error),
                                record=False,
                            )
                        )
                        _record(context, source_ref, Disposition.QUARANTINED, reason=str(error))
                        mapped = {"id": family_id, "centre_id": None}
                        unresolved = True
                        mapping_failed = True
                    try:
                        if mapping_failed:
                            pass
                        elif unresolved:
                            session.add(Family(**mapped))
                            _record(
                                context,
                                source_ref,
                                Disposition.QUARANTINED,
                                reason="family centre requires a reviewed mapping",
                            )
                        else:
                            session.add(Family(**mapped))
                            session.flush()
                            _record(context, source_ref, Disposition.MIGRATE, target=family_id)
                        if not mapping_failed:
                            processed += 1
                    except (TypeError, ValueError) as error:
                        issues.append(
                            _issue(
                                context,
                                "FAMILY_MAPPING_INVALID",
                                source_ref,
                                str(error),
                                record=False,
                            )
                        )
                        _record(context, source_ref, Disposition.QUARANTINED, reason=str(error))
                        unresolved = True
                if issue is not None:
                    context.add_issue(issue)
                    if not archived and not (resolution == "MIGRATE" and not unresolved):
                        issues.append(issue.issue_id)
                phone_tree = values.get("family_phonetree_form")
                if phone_tree:
                    context.media_references.setdefault("family_phone_tree", []).append(
                        {
                            "source_table": "sangat_family",
                            "source_primary_key": family_source_id,
                            "source_row_hash": source_ref.source_row_hash,
                            "relative_path": phone_tree,
                        }
                    )

                for member in member_values:
                    member_values_dict = dict(member)
                    member_ref = SourceRef.from_row(
                        "sangat_family_member", member["id"], member_values_dict
                    )
                    member_id = str(context.target_id("sangat_family_member", member["id"]))
                    sangat_id = member["sangat_member_id"]
                    if archived:
                        _record(
                            context,
                            member_ref,
                            Disposition.ARCHIVED_EXCEPTION,
                            archive=f"archive:sangat_family_member:{member['id']}",
                            reason="reviewed family archive exception",
                        )
                        continue
                    if unresolved or sangat_id not in imported_people:
                        reason = (
                            "family centre is unresolved"
                            if unresolved
                            else "member person is quarantined"
                        )
                        issues.append(
                            _issue(
                                context,
                                "FAMILY_MEMBER_DEPENDENCY",
                                member_ref,
                                reason,
                                record=False,
                            )
                        )
                        _record(context, member_ref, Disposition.QUARANTINED, reason=reason)
                        continue
                    try:
                        mapped_member = _mapped_fields(
                            bundle, "sangat_family_member", member_values_dict
                        )
                        mapped_member.update(
                            {
                                "id": member_id,
                                "family_id": family_id,
                                "sangat_id": str(context.target_id("sangat_person", sangat_id)),
                            }
                        )
                        session.add(FamilySangat(**mapped_member))
                        _record(context, member_ref, Disposition.MIGRATE, target=member_id)
                        processed += 1
                    except (TypeError, ValueError) as error:
                        issues.append(
                            _issue(
                                context,
                                "FAMILY_MEMBER_MAPPING_INVALID",
                                member_ref,
                                str(error),
                                record=False,
                            )
                        )
                        _record(context, member_ref, Disposition.QUARANTINED, reason=str(error))
        status = RunStatus.BLOCKED if issues else RunStatus.SUCCEEDED
        return StageResult("people", status, processed, tuple(issues))
    except Exception as error:
        session.rollback()
        return StageResult("people", RunStatus.FAILED, processed, tuple(issues), str(error))


run_people_stage = migrate_people

__all__ = ["family_decision_issues", "migrate_people", "run_people_stage"]
