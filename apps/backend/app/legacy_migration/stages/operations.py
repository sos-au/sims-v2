"""Operational legacy migration: event taxonomy, areas, assignments and waitlist."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Iterator, Mapping, Sequence
from datetime import date, datetime, timezone
from typing import Any

from sqlmodel import Session, select

from app.legacy_migration.context import MigrationContext
from app.legacy_migration.ledger import LedgerEntry
from app.legacy_migration.mappings import MappingBundle, MappingError
from app.legacy_migration.types import (
    DecisionDisposition,
    Disposition,
    MigrationIssue,
    RunStatus,
    SourceRef,
    StageResult,
)
from app.models.centre import Centre
from app.models.operational_placement import SevadarOperationalPlacement
from app.models.sangat import Sangat
from app.models.seva import Seva, SevaRole, SevaStatus
from app.models.seva_area import Event, EventType, SevaArea
from app.models.sevadar import Sevadar
from app.models.waitlist import (
    TransportMode,
    WaitlistEntry,
    WaitlistStatus,
    WaitlistType,
)

_MAX_SOURCE_ROWS = 100_000
_WAITLIST_TYPE_CODE = "SATSANG"
_EVENT_TYPE_CODES = {"regs": "regular_seva", "mastr": "master_tour"}


def _canonical_event_code(value: Any) -> str:
    result: list[str] = []
    separator_pending = False
    for character in str(value).casefold():
        if character.isalnum():
            result.append(character)
            separator_pending = False
        elif result and not separator_pending:
            result.append("_")
            separator_pending = True
    return "".join(result).strip("_")


class AreaHierarchyError(ValueError):
    """Raised when a source area tree is not a complete acyclic tree."""


def order_area_rows(rows: Iterable[Mapping[str, Any]]) -> tuple[Mapping[str, Any], ...]:
    """Return area rows parent-first, preserving stable source order among siblings."""
    values = tuple(rows)
    by_id: dict[Any, Mapping[str, Any]] = {}
    for row in values:
        key = row.get("id")
        if key in by_id:
            raise AreaHierarchyError(f"duplicate area id: {key}")
        by_id[key] = row
    for row in values:
        parent = row.get("parent_id")
        if parent is not None and parent not in by_id:
            raise AreaHierarchyError(f"missing parent: {parent}")
    state: dict[Any, int] = {}
    ordered: list[Mapping[str, Any]] = []

    def visit(key: Any) -> None:
        marker = state.get(key, 0)
        if marker == 1:
            raise AreaHierarchyError("cycle in area hierarchy")
        if marker == 2:
            return
        state[key] = 1
        parent = by_id[key].get("parent_id")
        if parent is not None:
            visit(parent)
        state[key] = 2
        ordered.append(by_id[key])

    for row in values:
        visit(row.get("id"))
    return tuple(ordered)


def _rows(
    source: sqlite3.Connection, table: str, order: str, *, batch_size: int
) -> Iterator[sqlite3.Row]:
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    cursor = source.execute(f'SELECT * FROM "{table}" ORDER BY {order} ASC')
    count = 0
    while batch := cursor.fetchmany(batch_size):
        for row in batch:
            count += 1
            if count > _MAX_SOURCE_ROWS:
                raise MappingError(f"source scan exceeds {_MAX_SOURCE_ROWS} rows: {table}")
            yield row


def _bundle(context: MigrationContext, source: sqlite3.Connection) -> MappingBundle:
    return context.mapping_bundle or MappingBundle.load(source_connection=source)


def _mapped(bundle: MappingBundle, table: str, values: Mapping[str, Any]) -> dict[str, Any]:
    mapped: dict[str, Any] = {}
    for column, mapping in bundle.fields[table].items():
        if mapping.action in {"migrate", "transform"} and mapping.target_column is not None:
            mapped[mapping.target_column] = values[column]
    return mapped


def _source_status_active(
    status_id: Any, code_rows: Mapping[tuple[str, Any], Mapping[str, Any]]
) -> bool:
    status = code_rows.get(("status", status_id))
    if status is None:
        raise MappingError(f"area status code is missing: {status_id}")
    if str(status_id).upper() in {"CLOSD", "INACTV", "P2014"}:
        return False
    description = " ".join(
        str(status.get(field, "")).casefold() for field in ("short_description", "long_description")
    )
    return not any(
        term in description for term in ("inactive", "retired", "closed", "prior to 2014")
    )


def _source_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    else:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return parsed.replace(tzinfo=parsed.tzinfo or timezone.utc).astimezone(timezone.utc)


def _source_date(value: Any, *, required: bool = False) -> date | None:
    if value is None or value == "":
        if required:
            raise MappingError("required source date is empty")
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def _ensure_operational_placement(
    context: MigrationContext,
    session: Session,
    values: Mapping[str, Any],
    event: Event,
    sevadar: Sevadar,
    sangat: Sangat,
    placement_ids: dict[tuple[str, str], str],
) -> None:
    if str(sangat.centre_id) == str(event.centre_id):
        return
    key = (str(sevadar.id), str(event.centre_id))
    if key in placement_ids:
        return
    existing = session.exec(
        select(SevadarOperationalPlacement).where(
            SevadarOperationalPlacement.sevadar_id == sevadar.id,
            SevadarOperationalPlacement.centre_id == event.centre_id,
            SevadarOperationalPlacement.status == "ACTIVE",
        )
    ).first()
    if existing is not None:
        placement_ids[key] = str(existing.id)
        return
    placement_id = str(
        context.target_id(
            "sevadar_operational_placement",
            f"legacy:{values['sevadar_id']}:{values['centre_id']}:{event.centre_id}",
        )
    )
    session.add(
        SevadarOperationalPlacement(
            id=placement_id,
            sevadar_id=sevadar.id,
            centre_id=event.centre_id,
            status="ACTIVE",
            valid_from=_source_datetime(values["created_dttm"]),
            reason="source assignment uses a centre distinct from the home centre",
            created_by=values.get("created_by"),
            updated_by=values.get("updated_by"),
            created_at=_source_datetime(values["created_dttm"]),
            updated_at=_source_datetime(values["updated_dttm"]),
        )
    )
    placement_ids[key] = placement_id


def _archive(source_ref: SourceRef) -> str:
    return f"archive:{source_ref.source_table}:{source_ref.source_primary_key}"


def _record(
    context: MigrationContext,
    source_ref: SourceRef,
    disposition: Disposition,
    *,
    target: str | None = None,
    reason: str = "",
) -> None:
    if context.ledger is not None:
        archive = (
            _archive(source_ref)
            if disposition in {Disposition.TRANSFORMED, Disposition.ARCHIVED_EXCEPTION}
            else None
        )
        context.ledger.add_entry(
            LedgerEntry(
                source_ref,
                disposition,
                target_ref=target,
                archive_ref=archive,
                reason=reason,
            )
        )


def _ref_for_id(source: sqlite3.Connection, table: str, key: Any) -> SourceRef | None:
    row = source.execute(f'SELECT * FROM "{table}" WHERE "id" = ?', (key,)).fetchone()
    return None if row is None else SourceRef.from_row(table, key, dict(row))


def _issue(
    context: MigrationContext,
    issue_ids: list[str],
    kind: str,
    source_ref: SourceRef,
    summary: str,
    *,
    dependent: Sequence[SourceRef] = (),
) -> MigrationIssue:
    issue = MigrationIssue(
        kind,
        source_ref,
        summary,
        tuple(ref.source_primary_key for ref in dependent),
        tuple(ref.source_row_hash for ref in dependent),
    )
    context.add_issue(issue)
    issue_ids.append(issue.issue_id)
    _record(context, source_ref, Disposition.QUARANTINED, reason=summary)
    return issue


def _decision(context: MigrationContext, issue_id: str) -> Mapping[str, Any] | None:
    for item in context.decisions:
        if item.get("issue_id") == issue_id:
            return item
    return None


def _source_ref(table: str, row: Mapping[str, Any], key: str = "id") -> SourceRef:
    return SourceRef.from_row(table, row[key], row)


def _event_type_rows(source: sqlite3.Connection, *, batch_size: int) -> tuple[sqlite3.Row, ...]:
    return tuple(
        row
        for row in _rows(
            source,
            "configmgmt_codes",
            '"field_name", "sequence", "field_value"',
            batch_size=batch_size,
        )
        if str(row["field_name"]).casefold() == "event type"
    )


def _evidence_key(ref: SourceRef) -> str:
    return f"{ref.source_table}:{ref.source_primary_key}"


def _synthetic_key(*values: object) -> str:
    return "|".join(f"{len(str(value))}:{value}" for value in values)


def _import_event_types(
    context: MigrationContext,
    source: sqlite3.Connection,
    bundle: MappingBundle,
    issue_ids: list[str],
    *,
    batch_size: int,
) -> int:
    processed = 0
    seen_codes: dict[str, SourceRef] = {}
    for row in _event_type_rows(source, batch_size=batch_size):
        values = dict(row)
        ref = _source_ref("configmgmt_codes", values, "field_value")
        reference_issue = next(
            (
                issue
                for issue in context.issues
                if issue.kind == "EVENT_TYPE_MAPPING_INVALID" and issue.source == ref
            ),
            None,
        )
        if reference_issue is not None:
            issue_ids.append(reference_issue.issue_id)
            _record(context, ref, Disposition.QUARANTINED, reason=reference_issue.summary)
            continue
        source_code = _canonical_event_code(values["field_value"])
        canonical_code = _EVENT_TYPE_CODES.get(source_code, source_code)
        if not canonical_code:
            issue = MigrationIssue(
                "EVENT_TYPE_MAPPING_INVALID",
                ref,
                "event type code is empty after canonicalisation",
            )
            context.add_issue(issue)
            issue_ids.append(issue.issue_id)
            _record(context, ref, Disposition.QUARANTINED, reason=issue.summary)
            continue
        previous = seen_codes.get(canonical_code)
        if previous is not None:
            issue = MigrationIssue(
                "EVENT_TYPE_CANONICAL_COLLISION",
                ref,
                f"event type canonical code collides with source row {previous.source_primary_key}",
                (_evidence_key(previous),),
                (previous.source_row_hash,),
            )
            context.add_issue(issue)
            issue_ids.append(issue.issue_id)
            _record(context, ref, Disposition.QUARANTINED, reason=issue.summary)
            continue
        seen_codes[canonical_code] = ref
        target_id = str(context.target_id("configmgmt_codes", values["field_value"]))
        try:
            created = _source_datetime(values["created_dttm"])
            updated = _source_datetime(values["updated_dttm"])
            event_type = EventType(
                id=target_id,
                code=canonical_code,
                name=str(
                    values.get("long_description")
                    or values.get("short_description")
                    or values["field_value"]
                ),
                is_active=str(values.get("effective_status", "A")).upper() == "A",
                created_by=values.get("created_by"),
                updated_by=values.get("updated_by"),
                created_at=created,
                updated_at=updated,
            )
            context.target_session.add(event_type)
            _record(context, ref, Disposition.MIGRATE, target=target_id)
            processed += 1
        except (MappingError, TypeError, ValueError) as error:
            issue = MigrationIssue(
                "EVENT_TYPE_MAPPING_INVALID",
                ref,
                str(error),
            )
            context.add_issue(issue)
            issue_ids.append(issue.issue_id)
            _record(context, ref, Disposition.QUARANTINED, reason=str(error))
    context.target_session.flush()
    return processed


def _event_type_id(context: MigrationContext, source_code: Any) -> str:
    if source_code is None:
        raise MappingError("event type reference is empty")
    return str(context.target_id("configmgmt_codes", str(source_code)))


def _import_events(
    context: MigrationContext,
    source: sqlite3.Connection,
    bundle: MappingBundle,
    issue_ids: list[str],
    *,
    batch_size: int,
) -> int:
    processed = 0
    for row in _rows(source, "sevamgmt_event", '"id"', batch_size=batch_size):
        values = dict(row)
        ref = _source_ref("sevamgmt_event", values)
        target_id = str(context.target_id("sevamgmt_event", values["id"]))
        try:
            centre_id = str(context.target_id("configmgmt_centre", values["centre_id"]))
            if context.target_session.get(Centre, centre_id) is None:
                raise MappingError("event centre source reference was not imported")
            event_type_id = _event_type_id(context, values.get("type_id"))
            if context.target_session.get(EventType, event_type_id) is None:
                raise MappingError("event type source reference was not imported")
            date_error: str | None = None
            try:
                start_date = _source_date(values.get("start_date"))
            except (TypeError, ValueError) as error:
                start_date = None
                date_error = f"start date: {error}"
            try:
                end_date = _source_date(values.get("end_date"))
            except (TypeError, ValueError) as error:
                end_date = None
                date_error = (
                    f"{date_error}; end date: {error}" if date_error else f"end date: {error}"
                )
            chronology_exception = False
            if date_error is not None:
                chronology_issue = MigrationIssue(
                    "EVENT_MAPPING_INVALID", ref, f"event date is invalid: {date_error}"
                )
                context.add_issue(chronology_issue)
                decision = _decision(context, chronology_issue.issue_id)
                resolution = decision.get("resolution") if decision else None
                if resolution == "ARCHIVE":
                    _record(
                        context,
                        ref,
                        Disposition.ARCHIVED_EXCEPTION,
                        reason=str(decision.get("rationale", "")).strip(),
                    )
                    continue
                corrected_end_date = decision.get("corrected_end_date") if decision else None
                if resolution != "MIGRATE" or start_date is None or corrected_end_date is None:
                    issue_ids.append(chronology_issue.issue_id)
                    _record(context, ref, Disposition.QUARANTINED, reason=chronology_issue.summary)
                    continue
                try:
                    end_date = _source_date(corrected_end_date, required=True)
                except (TypeError, ValueError) as error:
                    issue_ids.append(chronology_issue.issue_id)
                    _record(context, ref, Disposition.QUARANTINED, reason=str(error))
                    continue
                if end_date < start_date:
                    issue_ids.append(chronology_issue.issue_id)
                    _record(
                        context,
                        ref,
                        Disposition.QUARANTINED,
                        reason="reviewed event end date is before start date",
                    )
                    continue
                chronology_exception = True
            if start_date is not None and end_date is not None and end_date < start_date:
                chronology_issue = MigrationIssue(
                    "EVENT_MAPPING_INVALID",
                    ref,
                    "event end date is before start date",
                )
                context.add_issue(chronology_issue)
                decision = _decision(context, chronology_issue.issue_id)
                if decision and decision.get("resolution") == "ARCHIVE":
                    _record(
                        context,
                        ref,
                        Disposition.ARCHIVED_EXCEPTION,
                        reason=str(decision.get("rationale", "")).strip(),
                    )
                    continue
                if not decision or decision.get("resolution") != "MIGRATE":
                    issue_ids.append(chronology_issue.issue_id)
                    _record(context, ref, Disposition.QUARANTINED, reason=chronology_issue.summary)
                    continue
                corrected_end_date = decision.get("corrected_end_date")
                if corrected_end_date is None:
                    issue_ids.append(chronology_issue.issue_id)
                    _record(
                        context,
                        ref,
                        Disposition.QUARANTINED,
                        reason="event chronology decision has no corrected end date",
                    )
                    continue
                end_date = _source_date(corrected_end_date, required=True)
                if end_date < start_date:
                    issue_ids.append(chronology_issue.issue_id)
                    _record(
                        context,
                        ref,
                        Disposition.QUARANTINED,
                        reason="reviewed event end date is before start date",
                    )
                    continue
                chronology_exception = True
            mapped = _mapped(bundle, "sevamgmt_event", values)
            for key in (
                "id",
                "created_by",
                "updated_by",
                "centre_id",
                "event_type_id",
                "name",
                "start_date",
                "end_date",
            ):
                mapped.pop(key, None)
            event = Event(
                **mapped,
                id=target_id,
                centre_id=centre_id,
                event_type_id=event_type_id,
                name=str(values["name"]),
                start_date=start_date,
                end_date=end_date,
                notes=None,
                created_by=values.get("created_by"),
                updated_by=values.get("updated_by"),
                created_at=_source_datetime(values["created_dttm"]),
                updated_at=_source_datetime(values["updated_dttm"]),
            )
            context.target_session.add(event)
            reason = (
                "event end date corrected by reviewed decision"
                if chronology_exception
                else "event imported with source centre and type IDs"
            )
            _record(context, ref, Disposition.MIGRATE, target=target_id, reason=reason)
            processed += 1
        except (MappingError, TypeError, ValueError) as error:
            _issue(context, issue_ids, "EVENT_MAPPING_INVALID", ref, str(error))
    context.target_session.flush()
    return processed


_INVALID_CENTRE_SCOPE = "__INVALID_CENTRE__"


def _centre_scope(value: Any) -> int | str:
    try:
        return int(value)
    except TypeError, ValueError:
        return _INVALID_CENTRE_SCOPE


def _area_scope_rows(
    source: sqlite3.Connection, *, batch_size: int
) -> dict[Any, tuple[int | str, ...]]:
    scopes: dict[Any, set[int | str]] = {}
    for row in _rows(source, "sevamgmt_seva", '"assigned_team_id", "id"', batch_size=batch_size):
        scopes.setdefault(row["assigned_team_id"], set()).add(_centre_scope(row["centre_id"]))
    return {key: tuple(sorted(value, key=str)) for key, value in scopes.items()}


def _area_nodes(
    context: MigrationContext,
    source: sqlite3.Connection,
    issue_ids: list[str],
    *,
    batch_size: int,
) -> tuple[
    dict[Any, str],
    dict[Any, tuple[str, tuple[str, ...], tuple[str, ...]]],
    dict[Any, tuple[int | str, ...]],
    int,
]:
    raw_rows = [
        dict(row)
        for row in _rows(source, "sevamgmt_seva_area_detail", '"id"', batch_size=batch_size)
    ]
    try:
        rows = list(order_area_rows(raw_rows))
    except AreaHierarchyError as error:
        for values in raw_rows:
            _issue(
                context,
                issue_ids,
                "SEVA_AREA_HIERARCHY_INVALID",
                _source_ref("sevamgmt_seva_area_detail", values),
                str(error),
            )
        rows = []
    assignment_refs: dict[Any, list[SourceRef]] = {}
    scopes: dict[Any, set[int | str]] = {}
    for row in _rows(source, "sevamgmt_seva", '"id"', batch_size=batch_size):
        ref = _source_ref("sevamgmt_seva", dict(row))
        assignment_refs.setdefault(row["assigned_team_id"], []).append(ref)
        centre_id = _centre_scope(row["centre_id"])
        scopes.setdefault(row["assigned_team_id"], set()).add(centre_id)
    area_centres = {key: tuple(sorted(value, key=str)) for key, value in scopes.items()}
    source_centre_ids = {
        row["centre_id"]
        for row in _rows(source, "configmgmt_centre", '"centre_id"', batch_size=batch_size)
    }
    code_rows = {
        (str(row["field_name"]).casefold(), row["field_value"]): dict(row)
        for row in _rows(
            source,
            "configmgmt_codes",
            '"field_name", "sequence", "field_value"',
            batch_size=batch_size,
        )
    }
    session = context.target_session
    detail_ids: dict[Any, str] = {}
    area_ids: dict[tuple[str, str, int | str, str], str] = {}
    category_ids: dict[tuple[str, int, str], str] = {}
    archived: dict[Any, tuple[str, tuple[str, ...], tuple[str, ...]]] = {}
    imported = 0
    valid_rows: list[
        tuple[dict[str, Any], int, str, str, str, int, bool, dict[str, Any], dict[str, Any]]
    ] = []
    for source_order, values in enumerate(rows):
        ref = _source_ref("sevamgmt_seva_area_detail", values)
        centres = area_centres.get(values["id"], ())
        if not centres:
            issue = MigrationIssue(
                "SEVA_AREA_CENTRE_UNRESOLVED",
                ref,
                "area has no dependent centre scope",
            )
            context.add_issue(issue)
            decision = _decision(context, issue.issue_id)
            resolution = decision.get("resolution") if decision else None
            rationale = str(decision.get("rationale", "")).strip() if decision else ""
            if resolution == DecisionDisposition.ARCHIVE.value and rationale:
                archived[values["id"]] = (rationale, (), ())
                _record(context, ref, Disposition.ARCHIVED_EXCEPTION, reason=rationale)
                continue
            selected = decision.get("selected_centre_id") if decision else None
            try:
                selected_centre = int(str(selected))
            except TypeError, ValueError:
                selected_centre = -1
            selected_target = str(context.target_id("configmgmt_centre", selected_centre))
            if (
                resolution == DecisionDisposition.MIGRATE.value
                and selected_centre in source_centre_ids
                and session.get(Centre, selected_target) is not None
            ):
                centres = (selected_centre,)
            else:
                _record(context, ref, Disposition.QUARANTINED, reason=issue.summary)
                issue_ids.append(issue.issue_id)
                continue
        if len(centres) > 1:
            dependent = tuple(assignment_refs.get(values["id"], ()))
            issue = MigrationIssue(
                "SEVA_AREA_CENTRE_REUSE",
                ref,
                "area is reused across incompatible centres",
                tuple(_evidence_key(item) for item in dependent),
                tuple(item.source_row_hash for item in dependent),
            )
            context.add_issue(issue)
            decision = _decision(context, issue.issue_id)
            resolution = decision.get("resolution") if decision else None
            rationale = str(decision.get("rationale", "")).strip() if decision else ""
            dependent_ids = tuple(decision.get("dependent_row_ids", ())) if decision else ()
            dependent_hashes = tuple(decision.get("dependent_row_hashes", ())) if decision else ()
            evidence_matches = (
                dependent_ids == issue.dependent_row_ids
                and dependent_hashes == issue.dependent_row_hashes
            )
            if resolution == DecisionDisposition.ARCHIVE.value and rationale and evidence_matches:
                archived[values["id"]] = (
                    rationale,
                    issue.dependent_row_ids,
                    issue.dependent_row_hashes,
                )
                _record(context, ref, Disposition.ARCHIVED_EXCEPTION, reason=rationale)
                continue
            selected = decision.get("selected_centre_id") if decision else None
            if resolution == DecisionDisposition.MIGRATE.value and selected is not None:
                try:
                    selected_centre = int(str(selected))
                except ValueError:
                    selected_centre = -1
                centres = (selected_centre,) if selected_centre in centres else ()
            else:
                centres = ()
            if not centres:
                _record(context, ref, Disposition.QUARANTINED, reason=issue.summary)
                issue_ids.append(issue.issue_id)
                continue
        category = values.get("category_id")
        category_code = code_rows.get(("seva category", category))
        area_code = values.get("seva_area_id")
        area_parent_code = code_rows.get(("seva area", area_code))
        if category_code is None or area_parent_code is None:
            _issue(
                context,
                issue_ids,
                "SEVA_AREA_MISSING_PARENT",
                ref,
                "area category or parent code is missing",
            )
            continue
        centre_source_id = centres[0]
        try:
            area_is_active = _source_status_active(values.get("status_id"), code_rows)
        except MappingError as error:
            _issue(context, issue_ids, "SEVA_AREA_MAPPING_INVALID", ref, str(error))
            continue
        valid_rows.append(
            (
                values,
                centre_source_id,
                str(category),
                str(area_code),
                str(values["event_type_id"]),
                source_order,
                area_is_active,
                category_code,
                area_parent_code,
            )
        )
    for (
        values,
        centre_source_id,
        category,
        area_code,
        source_event_type,
        source_order,
        area_is_active,
        category_code,
        area_parent_code,
    ) in valid_rows:
        ref = _source_ref("sevamgmt_seva_area_detail", values)
        event_type_id = _event_type_id(context, values.get("event_type_id"))
        if session.get(EventType, event_type_id) is None:
            ref = _source_ref("sevamgmt_seva_area_detail", values)
            _issue(
                context,
                issue_ids,
                "SEVA_AREA_MAPPING_INVALID",
                ref,
                "area event type source reference was not imported",
            )
            continue
        try:
            created_at = _source_datetime(values["created_dttm"])
            updated_at = _source_datetime(values["updated_dttm"])
        except (MappingError, TypeError, ValueError) as error:
            _issue(context, issue_ids, "SEVA_AREA_MAPPING_INVALID", ref, str(error))
            continue
        try:
            centre_id = str(context.target_id("configmgmt_centre", centre_source_id))
            if session.get(Centre, centre_id) is None:
                raise MappingError("area centre source reference was not imported")
            category_key = (category, centre_source_id, source_event_type)
            category_target = category_ids.get(category_key)
            synthetic_scope = _synthetic_key(category, source_event_type, centre_source_id)
            if category_target is None:
                category_target = str(context.target_id("seva_area_category", synthetic_scope))
                code = category_code
                session.add(
                    SevaArea(
                        id=category_target,
                        parent_centre_id=centre_id,
                        parent_id=None,
                        event_type_id=event_type_id,
                        name=str(code.get("long_description") or category),
                        code=f"legacy-category-{synthetic_scope}",
                        sort_order=int(
                            source_order if code.get("sequence") is None else code["sequence"]
                        ),
                        is_active=str(code.get("effective_status", "A")).upper() == "A",
                    )
                )
                category_ids[category_key] = category_target
            area_key = (area_code, category, centre_source_id, source_event_type)
            parent_target = area_ids.get(area_key)
            if parent_target is None:
                area_identifier = _synthetic_key(
                    area_code, category, source_event_type, centre_source_id
                )
                parent_target = str(context.target_id("seva_area_parent", area_identifier))
                code = area_parent_code
                session.add(
                    SevaArea(
                        id=parent_target,
                        parent_centre_id=centre_id,
                        parent_id=category_target,
                        event_type_id=event_type_id,
                        name=str(code.get("long_description") or area_code),
                        code=f"legacy-area-{area_identifier}",
                        depth=1,
                        sort_order=int(
                            source_order if code.get("sequence") is None else code["sequence"]
                        ),
                        is_active=str(code.get("effective_status", "A")).upper() == "A",
                    )
                )
                area_ids[area_key] = parent_target
            target_id = str(context.target_id("sevamgmt_seva_area_detail", values["id"]))
            session.add(
                SevaArea(
                    id=target_id,
                    parent_centre_id=centre_id,
                    parent_id=parent_target,
                    event_type_id=event_type_id,
                    name=str(values["seva_sub_area"]),
                    code=f"legacy-detail-{values['id']}",
                    depth=2,
                    created_at=created_at,
                    updated_at=updated_at,
                    sort_order=source_order,
                    is_active=area_is_active,
                    created_by=values.get("created_by"),
                    updated_by=values.get("updated_by"),
                )
            )
            _record(
                context,
                _source_ref("sevamgmt_seva_area_detail", values),
                Disposition.MIGRATE,
                target=target_id,
                reason="area imported with category and parent source-code relationships",
            )
            detail_ids[values["id"]] = target_id
            imported += 1
        except (MappingError, TypeError, ValueError) as error:
            _issue(context, issue_ids, "SEVA_AREA_MAPPING_INVALID", ref, str(error))
    session.flush()
    return detail_ids, archived, area_centres, imported


def _assignment_scope_issue(
    context: MigrationContext,
    source_ref: SourceRef,
    dependent: Sequence[SourceRef],
    issue_ids: list[str],
) -> MigrationIssue:
    return _issue(
        context,
        issue_ids,
        "SEVA_SCOPE_CONFLICT",
        source_ref,
        "assignment centre, event, sevadar and area scopes conflict",
        dependent=dependent,
    )


def _decision_area(
    context: MigrationContext,
    session: Session,
    decision: Mapping[str, Any],
    event: Event | None,
    derived_area_ids: dict[tuple[str, str, str], str],
) -> SevaArea | None:
    selected_area = decision.get("selected_area_id")
    if selected_area is None:
        return None
    selected_key: str | int
    if isinstance(selected_area, int) or str(selected_area).isdigit():
        selected_key = int(selected_area)
        selected_area_id = str(context.target_id("sevamgmt_seva_area_detail", selected_key))
    else:
        selected_key = str(selected_area)
        selected_area_id = str(selected_area)
    area = session.get(SevaArea, selected_area_id)
    if (
        area is None
        or event is None
        or (
            str(area.event_type_id) == str(event.event_type_id)
            and str(area.parent_centre_id) == str(event.centre_id)
        )
    ):
        return area
    key = (
        str(selected_key),
        str(event.event_type_id),
        str(event.centre_id),
    )
    derived_id = derived_area_ids.get(key)
    if derived_id is None:
        derived_id = str(
            context.target_id(
                "sevamgmt_seva_area_detail",
                f"derived:{selected_key}:{event.event_type_id}:{event.centre_id}",
            )
        )
        existing = session.get(SevaArea, derived_id)
        if existing is None:
            session.add(
                SevaArea(
                    id=derived_id,
                    parent_centre_id=event.centre_id,
                    parent_id=area.parent_id,
                    event_type_id=event.event_type_id,
                    name=area.name,
                    code=f"legacy-derived-{selected_key}-{event.event_type_id}"[:120],
                    depth=area.depth,
                    sort_order=area.sort_order,
                    is_active=area.is_active,
                    created_by="initial_migration",
                    updated_by="initial_migration",
                    created_at=area.created_at,
                    updated_at=area.updated_at,
                )
            )
        derived_area_ids[key] = derived_id
    return session.get(SevaArea, derived_id) or SevaArea(
        id=derived_id,
        parent_centre_id=event.centre_id,
        parent_id=area.parent_id,
        event_type_id=event.event_type_id,
        name=area.name,
        code=f"legacy-derived-{selected_key}-{event.event_type_id}"[:120],
        depth=area.depth,
        sort_order=area.sort_order,
        is_active=area.is_active,
    )


def _import_assignments(
    context: MigrationContext,
    source: sqlite3.Connection,
    bundle: MappingBundle,
    area_ids: Mapping[Any, str],
    archived_areas: Mapping[Any, tuple[str, tuple[str, ...], tuple[str, ...]]],
    issue_ids: list[str],
    *,
    batch_size: int,
) -> int:
    processed = 0
    session = context.target_session
    placement_ids: dict[tuple[str, str], str] = {}
    derived_area_ids: dict[tuple[str, str, str], str] = {}
    for row in _rows(source, "sevamgmt_seva", '"id"', batch_size=batch_size):
        values = dict(row)
        ref = _source_ref("sevamgmt_seva", values)
        archive = archived_areas.get(values.get("assigned_team_id"))
        dependent = tuple(
            ref_item
            for ref_item in (
                _ref_for_id(source, "sevamgmt_event", values.get("event_id")),
                _ref_for_id(source, "sevamgmt_seva_area_detail", values.get("assigned_team_id")),
                _ref_for_id(source, "sevamgmt_sevadar", values.get("sevadar_id")),
            )
            if ref_item is not None
        )
        if archive is not None:
            rationale, dependent_ids, dependent_hashes = archive
            evidence_matches = (
                _evidence_key(ref) in dependent_ids and ref.source_row_hash in dependent_hashes
            )
            assignment_issue = MigrationIssue(
                "SEVA_SCOPE_CONFLICT",
                ref,
                "assignment decision contradicts archived area outcome",
                tuple(_evidence_key(item) for item in dependent),
                tuple(item.source_row_hash for item in dependent),
            )
            assignment_decision = next(
                (
                    decision
                    for decision in context.decisions
                    if decision.get("issue_id") == assignment_issue.issue_id
                ),
                None,
            )
            contradictory = assignment_decision is not None and assignment_decision.get(
                "resolution"
            ) in {
                DecisionDisposition.MIGRATE.value,
                DecisionDisposition.DEACTIVATE.value,
            }
            if (
                evidence_matches
                and assignment_decision is not None
                and assignment_decision.get("resolution") == DecisionDisposition.ARCHIVE.value
            ):
                _record(context, ref, Disposition.ARCHIVED_EXCEPTION, reason=rationale)
                processed += 1
                continue
            if contradictory:
                context.add_issue(assignment_issue)
                _record(context, ref, Disposition.QUARANTINED, reason=assignment_issue.summary)
                issue_ids.append(assignment_issue.issue_id)
                continue
        target_id = str(context.target_id("sevamgmt_seva", values["id"]))
        event_id = str(context.target_id("sevamgmt_event", values.get("event_id")))
        sevadar_id = str(context.target_id("sevamgmt_sevadar", values.get("sevadar_id")))
        area_id = area_ids.get(values.get("assigned_team_id"))
        event = session.get(Event, event_id)
        sevadar = session.get(Sevadar, sevadar_id)
        sangat = session.get(Sangat, sevadar.sangat_id) if sevadar is not None else None
        area = session.get(SevaArea, area_id) if area_id else None
        valid_scope = (
            event is not None
            and sevadar is not None
            and sangat is not None
            and area is not None
            and area.depth == 2
            and str(area.parent_centre_id) == str(event.centre_id)
            and str(area.event_type_id) == str(event.event_type_id)
        )
        dependent = tuple(
            ref_item
            for ref_item in (
                _ref_for_id(source, "sevamgmt_event", values.get("event_id")),
                _ref_for_id(source, "sevamgmt_seva_area_detail", values.get("assigned_team_id")),
                _ref_for_id(source, "sevamgmt_sevadar", values.get("sevadar_id")),
            )
            if ref_item is not None
        )
        if not valid_scope:
            issue = MigrationIssue(
                "SEVA_SCOPE_CONFLICT",
                ref,
                "assignment centre, event, sevadar and area scopes conflict",
                tuple(_evidence_key(item) for item in dependent),
                tuple(item.source_row_hash for item in dependent),
            )
            context.add_issue(issue)
            decision = _decision(context, issue.issue_id)
            resolution = decision.get("resolution") if decision else None
            rationale = str(decision.get("rationale", "")).strip() if decision else ""
            if resolution == DecisionDisposition.ARCHIVE.value and rationale:
                _record(context, ref, Disposition.ARCHIVED_EXCEPTION, reason=rationale)
                processed += 1
                continue
            status_override: SevaStatus | None = None
            if resolution in {
                DecisionDisposition.MIGRATE.value,
                DecisionDisposition.DEACTIVATE.value,
            }:
                selected_event = decision.get("selected_event_id") if decision else None
                if selected_event is not None:
                    selected_value = str(selected_event)
                    event_id = (
                        str(context.target_id("sevamgmt_event", int(selected_value)))
                        if selected_value.isdigit()
                        else selected_value
                    )
                    event = session.get(Event, event_id)
                if decision is not None and decision.get("selected_area_id") is not None:
                    area = _decision_area(
                        context,
                        session,
                        decision,
                        event,
                        derived_area_ids,
                    )
                selected_centre = decision.get("selected_centre_id") if decision else None
                selected_target_centre = None
                if selected_centre is not None:
                    selected_value = str(selected_centre)
                    selected_target_centre = (
                        str(context.target_id("configmgmt_centre", int(selected_value)))
                        if selected_value.isdigit()
                        else selected_value
                    )
                valid_scope = (
                    area is not None
                    and area.depth == 2
                    and event is not None
                    and sevadar is not None
                    and sangat is not None
                    and str(area.parent_centre_id) == str(event.centre_id)
                    and str(area.event_type_id) == str(event.event_type_id)
                    and (
                        selected_target_centre is None
                        or selected_target_centre == str(event.centre_id)
                    )
                )
                if valid_scope and resolution == DecisionDisposition.DEACTIVATE.value:
                    status_override = SevaStatus.INACTIVE
            if not valid_scope:
                _record(context, ref, Disposition.QUARANTINED, reason=issue.summary)
                issue_ids.append(issue.issue_id)
                continue
        else:
            status_override = None
        try:
            start_date = _source_date(values.get("start_date"))
            end_date = _source_date(values.get("end_date"))
            assignment_date_exception = (
                end_date is not None and start_date is not None and end_date < start_date
            )
            if assignment_date_exception:
                end_date = start_date
            role = bundle.code("Role", str(values["role_id"]), "seva", "role")
            status = status_override or SevaStatus(
                bundle.code("Status", str(values["status_id"]), "seva", "status")
            )
            assignment = Seva(
                id=target_id,
                sevadar_id=sevadar_id,
                event_id=event_id,
                seva_area_id=str(area.id),
                role=SevaRole(role),
                status=status,
                start_date=start_date,
                end_date=end_date,
                comments=values.get("comments"),
                created_by=values.get("created_by"),
                updated_by=values.get("updated_by"),
                created_at=_source_datetime(values["created_dttm"]),
                updated_at=_source_datetime(values["updated_dttm"]),
            )
            _ensure_operational_placement(
                context,
                session,
                values,
                event,
                sevadar,
                sangat,
                placement_ids,
            )
            session.add(assignment)
            _record(
                context,
                ref,
                Disposition.MIGRATE,
                target=target_id,
                reason=(
                    "assignment dates normalised by reviewed migration policy"
                    if assignment_date_exception
                    else "assignment joined by source IDs"
                ),
            )
            processed += 1
        except (MappingError, TypeError, ValueError) as error:
            _issue(context, issue_ids, "SEVA_MAPPING_INVALID", ref, str(error))
    session.flush()
    return processed


def _waitlist_type(context: MigrationContext, session: Session) -> str:
    existing = session.exec(
        select(WaitlistType).where(WaitlistType.code == _WAITLIST_TYPE_CODE)
    ).first()
    if existing is not None:
        return str(existing.id)
    target_id = str(context.target_id("waitlist_type", _WAITLIST_TYPE_CODE))
    session.add(WaitlistType(id=target_id, code=_WAITLIST_TYPE_CODE, name="Satsang"))
    session.flush()
    return target_id


def _import_waitlist(
    context: MigrationContext,
    source: sqlite3.Connection,
    bundle: MappingBundle,
    issue_ids: list[str],
    *,
    batch_size: int,
) -> int:
    session = context.target_session
    waitlist_type_id = _waitlist_type(context, session)
    processed = 0
    position_by_centre: dict[str, int] = {}
    waitlist_keys: set[tuple[str, str, str]] = set()
    for row in _rows(source, "sevamgmt_waitlist", '"id"', batch_size=batch_size):
        values = dict(row)
        ref = _source_ref("sevamgmt_waitlist", values)
        try:
            revised_by_sevadar_id = None
            raw_revised_by = values.get("revised_waitlist_by_id")
            if raw_revised_by is not None and str(raw_revised_by) != "":
                raise MappingError(
                    "waitlist revised actor is a Sevadar and has no target User relationship"
                )
            sevadar_id = str(context.target_id("sevamgmt_sevadar", values["sevadar_id"]))
            sevadar = session.get(Sevadar, sevadar_id)
            if sevadar is None:
                raise MappingError("waitlist sevadar source reference was not imported")
            sangat_id = str(sevadar.sangat_id)
            sangat = session.get(Sangat, sangat_id)
            if sangat is None:
                raise MappingError("waitlist sangat source reference was not imported")
            centre_id = str(sangat.centre_id)
            identity_key = (sangat_id, waitlist_type_id, centre_id)
            if identity_key in waitlist_keys:
                _issue(
                    context, issue_ids, "WAITLIST_DUPLICATE", ref, "waitlist identity is duplicated"
                )
                continue
            waitlist_keys.add(identity_key)
            status = bundle.code(
                "Waitlist Status", str(values["status_id"]), "waitlist_entry", "status"
            )
            position_by_centre[centre_id] = position_by_centre.get(centre_id, 0) + 1
            raw_transport = values.get("transport_id")
            transport = (
                None
                if raw_transport is None or str(raw_transport) == ""
                else bundle.code(
                    "Transport", str(raw_transport), "waitlist_entry", "transport_mode"
                )
            )
            removed_at = (
                _source_datetime(values["updated_dttm"])
                if str(status) == WaitlistStatus.REMOVED.value
                else None
            )
            revised_by_sevadar_id = None
            raw_revised_by = values.get("revised_waitlist_by_id")
            if raw_revised_by is not None and str(raw_revised_by) != "":
                revised_by_sevadar_id = str(
                    context.target_id("sevamgmt_sevadar", int(raw_revised_by))
                )
                if session.get(Sevadar, revised_by_sevadar_id) is None:
                    raise MappingError("waitlist revised actor source reference was not imported")
            original_waitlisted_at = _source_date(values.get("original_waitlist_on"), required=True)
            revised_waitlisted_at = _source_date(values.get("revised_waitlist_on"))
            revised_date_exception = (
                revised_waitlisted_at is not None and revised_waitlisted_at < original_waitlisted_at
            )
            if revised_date_exception:
                revised_waitlisted_at = original_waitlisted_at
            notes_parts: list[str] = []
            if values.get("caller_comments"):
                notes_parts.append(str(values["caller_comments"]))
            if values.get("caller_attempts") is not None:
                notes_parts.append(f"caller attempts: {values['caller_attempts']}")
            if revised_by_sevadar_id is not None:
                notes_parts.append(f"revised by sevadar: {revised_by_sevadar_id}")
            notes = " | ".join(notes_parts) or None
            target_id = str(context.target_id("sevamgmt_waitlist", values["id"]))
            entry = WaitlistEntry(
                id=target_id,
                sangat_id=sangat_id,
                waitlist_type_id=waitlist_type_id,
                centre_id=centre_id,
                position=position_by_centre[centre_id],
                status=WaitlistStatus(status),
                can_reach_on_time=values.get("can_reach_on_time"),
                has_family_dependent=values.get("family_dependent"),
                family_arrangement=values.get("family_arrangement"),
                original_waitlisted_at=original_waitlisted_at,
                revised_waitlisted_at=revised_waitlisted_at,
                removed_at=removed_at,
                revised_by_user_id=None,
                is_available=values.get("available"),
                notes=notes,
                created_by=values.get("created_by"),
                updated_by=values.get("updated_by"),
                created_at=_source_datetime(values["created_dttm"]),
                updated_at=_source_datetime(values["updated_dttm"]),
            )
            entry.transport_mode = TransportMode(transport) if transport is not None else None
            session.add(entry)
            _record(
                context,
                ref,
                Disposition.TRANSFORMED,
                target=target_id,
                reason=(
                    "waitlist dates normalised by reviewed migration policy"
                    if revised_date_exception
                    else (
                        "waitlist state and dates transformed; "
                        "caller history retained in source archive"
                    )
                ),
            )
            processed += 1
        except (MappingError, TypeError, ValueError) as error:
            _issue(context, issue_ids, "WAITLIST_MAPPING_INVALID", ref, str(error))
    session.flush()
    return processed


def migrate_operations(
    context: MigrationContext,
    source: sqlite3.Connection,
    decisions: tuple[Mapping[str, Any], ...] = (),
    *,
    batch_size: int = 256,
) -> StageResult:
    """Import operational rows after reference, people and sevadars."""
    if decisions:
        context.decisions = tuple(decisions)
    session = context.target_session
    issue_ids: list[str] = []
    processed = 0
    try:
        bundle = _bundle(context, source)
        with session.begin():
            processed += _import_event_types(
                context, source, bundle, issue_ids, batch_size=batch_size
            )
        with session.begin():
            processed += _import_events(context, source, bundle, issue_ids, batch_size=batch_size)
        with session.begin():
            area_ids, archived_areas, _, area_count = _area_nodes(
                context,
                source,
                issue_ids,
                batch_size=batch_size,
            )
            processed += area_count
        with session.begin():
            processed += _import_assignments(
                context,
                source,
                bundle,
                area_ids,
                archived_areas,
                issue_ids,
                batch_size=batch_size,
            )
        with session.begin():
            processed += _import_waitlist(context, source, bundle, issue_ids, batch_size=batch_size)
        return StageResult(
            "operations",
            RunStatus.BLOCKED if issue_ids else RunStatus.SUCCEEDED,
            processed,
            tuple(issue_ids),
        )
    except Exception as error:
        session.rollback()
        return StageResult("operations", RunStatus.FAILED, processed, tuple(issue_ids), str(error))


def operations_decision_issues(
    source: sqlite3.Connection,
    *,
    batch_size: int = 256,
) -> tuple[MigrationIssue, ...]:
    """Return stable assignment scope issues before reviewed decisions are validated."""
    event_rows = tuple(_rows(source, "sevamgmt_event", '"id"', batch_size=batch_size))
    events = {
        row["id"]: SourceRef.from_row("sevamgmt_event", row["id"], dict(row)) for row in event_rows
    }
    event_types = {row["id"]: row["type_id"] for row in event_rows}
    issues: list[MigrationIssue] = []
    for row in event_rows:
        issues_source = SourceRef.from_row("sevamgmt_event", row["id"], dict(row))
        try:
            start_date = _source_date(row["start_date"])
            end_date = _source_date(row["end_date"])
        except (TypeError, ValueError) as error:
            issues.append(
                MigrationIssue(
                    "EVENT_MAPPING_INVALID",
                    issues_source,
                    f"event date is invalid: {error}",
                )
            )
            continue
        if start_date is not None and end_date is not None and end_date < start_date:
            issues.append(
                MigrationIssue(
                    "EVENT_MAPPING_INVALID",
                    issues_source,
                    "event end date is before start date",
                )
            )
    sevadars = {
        row["id"]: SourceRef.from_row("sevamgmt_sevadar", row["id"], dict(row))
        for row in _rows(source, "sevamgmt_sevadar", '"id"', batch_size=batch_size)
    }
    area_rows = tuple(_rows(source, "sevamgmt_seva_area_detail", '"id"', batch_size=batch_size))
    areas = {
        row["id"]: SourceRef.from_row("sevamgmt_seva_area_detail", row["id"], dict(row))
        for row in area_rows
    }
    area_event_types = {row["id"]: row["event_type_id"] for row in area_rows}
    centres_by_area: dict[Any, set[Any]] = {}
    refs_by_area: dict[Any, list[SourceRef]] = {}
    assignment_rows = tuple(_rows(source, "sevamgmt_seva", '"id"', batch_size=batch_size))
    for row in assignment_rows:
        area_id = row["assigned_team_id"]
        centres_by_area.setdefault(area_id, set()).add(_centre_scope(row["centre_id"]))
        refs_by_area.setdefault(area_id, []).append(
            SourceRef.from_row("sevamgmt_seva", row["id"], dict(row))
        )
    for area_id, scopes in sorted(centres_by_area.items(), key=lambda item: str(item[0])):
        if len(scopes) > 1 and area_id in areas:
            dependent = tuple(refs_by_area.get(area_id, ()))
            issues.append(
                MigrationIssue(
                    "SEVA_AREA_CENTRE_REUSE",
                    areas[area_id],
                    "area is reused across incompatible centres",
                    tuple(_evidence_key(item) for item in dependent),
                    tuple(item.source_row_hash for item in dependent),
                )
            )
    for area_id, area_ref in areas.items():
        if area_id not in centres_by_area:
            issues.append(
                MigrationIssue(
                    "SEVA_AREA_CENTRE_UNRESOLVED",
                    area_ref,
                    "area has no dependent centre scope",
                )
            )
    for row in _rows(source, "sevamgmt_seva", '"id"', batch_size=batch_size):
        event = events.get(row["event_id"])
        sevadar = sevadars.get(row["sevadar_id"])
        area = areas.get(row["assigned_team_id"])
        scopes = centres_by_area.get(row["assigned_team_id"], set())
        if event is not None and sevadar is not None and area is not None and scopes:
            event_centre = event_source_centre(source, row["event_id"])
            if event_centre in scopes and str(area_event_types.get(row["assigned_team_id"])) == str(
                event_types.get(row["event_id"])
            ):
                continue
        dependencies = tuple(item for item in (event, area, sevadar) if item is not None)
        issues.append(
            MigrationIssue(
                "SEVA_SCOPE_CONFLICT",
                SourceRef.from_row("sevamgmt_seva", row["id"], dict(row)),
                "assignment centre, event, sevadar and area scopes conflict",
                tuple(_evidence_key(item) for item in dependencies),
                tuple(item.source_row_hash for item in dependencies),
            )
        )
    return tuple(issues)


def event_source_centre(source: sqlite3.Connection, event_id: Any) -> Any:
    row = source.execute(
        'SELECT "centre_id" FROM "sevamgmt_event" WHERE "id" = ?', (event_id,)
    ).fetchone()
    return row[0] if row is not None else None


def sevadar_source_centre(source: sqlite3.Connection, sevadar_id: Any) -> Any:
    row = source.execute(
        'SELECT "centre_id" FROM "sangat_person" '
        'JOIN "sevamgmt_sevadar" ON "sangat_person"."id" = "sevamgmt_sevadar"."person_id" '
        'WHERE "sevamgmt_sevadar"."id" = ?',
        (sevadar_id,),
    ).fetchone()
    return row[0] if row is not None else None


__all__ = [
    "AreaHierarchyError",
    "event_source_centre",
    "migrate_operations",
    "operations_decision_issues",
    "sevadar_source_centre",
]
run_operations_stage = migrate_operations
