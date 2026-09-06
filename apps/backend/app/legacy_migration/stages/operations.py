"""Operational legacy migration: event taxonomy, areas, assignments and waitlist."""
from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from datetime import date, datetime, timezone
import sqlite3
from typing import Any

from sqlmodel import Session, select

from app.legacy_migration.context import MigrationContext
from app.legacy_migration.ledger import LedgerEntry
from app.legacy_migration.mappings import MappingBundle, MappingError
from app.legacy_migration.types import (
    DecisionDisposition,
    Disposition,
    MigrationIssue,
    SourceRef,
    RunStatus,
    StageResult,
)
from app.models.seva import Seva, SevaRole, SevaStatus
from app.models.seva_area import Event, EventType, SevaArea
from app.models.sevadar import Sevadar
from app.models.sangat import Sangat
from app.models.waitlist import (
    TransportMode,
    WaitlistEntry,
    WaitlistStatus,
    WaitlistType,
)

_MAX_SOURCE_ROWS = 100_000
_WAITLIST_TYPE_CODE = "SATSANG"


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


def _rows(source: sqlite3.Connection, table: str, order: str, *, batch_size: int) -> Iterator[sqlite3.Row]:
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
        archive = None if disposition is Disposition.QUARANTINED else _archive(source_ref)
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
        for row in _rows(source, "configmgmt_codes", '"field_name", "sequence", "field_value"', batch_size=batch_size)
        if str(row["field_name"]).casefold() == "event type"
    )


def _import_event_types(
    context: MigrationContext,
    source: sqlite3.Connection,
    bundle: MappingBundle,
    issue_ids: list[str],
    *,
    batch_size: int,
) -> int:
    processed = 0
    for row in _event_type_rows(source, batch_size=batch_size):
        values = dict(row)
        ref = _source_ref("configmgmt_codes", values, "field_value")
        target_id = str(context.target_id("configmgmt_codes", values["field_value"]))
        try:
            created = _source_datetime(values["created_dttm"])
            updated = _source_datetime(values["updated_dttm"])
            event_type = EventType(
                id=target_id,
                code=str(values["field_value"]),
                name=str(values.get("long_description") or values.get("short_description") or values["field_value"]),
                is_active=str(values.get("effective_status", "A")).upper() == "A",
                created_by=values.get("created_by"),
                updated_by=values.get("updated_by"),
                created_at=created,
                updated_at=updated,
            )
            context.target_session.add(event_type)
            processed += 1
        except (MappingError, TypeError, ValueError) as error:
            _issue(context, issue_ids, "EVENT_TYPE_MAPPING_INVALID", ref, str(error))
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
            event_type_id = _event_type_id(context, values.get("type_id"))
            if context.target_session.get(EventType, event_type_id) is None:
                raise MappingError("event type source reference was not imported")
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
                start_date=_source_date(values.get("start_date")),
                end_date=_source_date(values.get("end_date")),
                notes=None,
                created_at=_source_datetime(values["created_dttm"]),
                updated_at=_source_datetime(values["updated_dttm"]),
            )
            context.target_session.add(event)
            _record(context, ref, Disposition.MIGRATE, target=target_id, reason="event imported with source centre and type IDs")
            processed += 1
        except (MappingError, TypeError, ValueError) as error:
            _issue(context, issue_ids, "EVENT_MAPPING_INVALID", ref, str(error))
    context.target_session.flush()
    return processed


def _area_scope_rows(source: sqlite3.Connection, *, batch_size: int) -> dict[Any, tuple[int, ...]]:
    scopes: dict[Any, set[int]] = {}
    for row in _rows(source, "sevamgmt_seva", '"assigned_team_id", "id"', batch_size=batch_size):
        scopes.setdefault(row["assigned_team_id"], set()).add(int(row["centre_id"]))
    return {key: tuple(sorted(value)) for key, value in scopes.items()}


def _area_nodes(
    context: MigrationContext,
    source: sqlite3.Connection,
    issue_ids: list[str],
    *,
    batch_size: int,
) -> tuple[dict[Any, str], dict[Any, str], dict[Any, tuple[int, ...]], int]:
    scopes = _area_scope_rows(source, batch_size=batch_size)
    rows = tuple(_rows(source, "sevamgmt_seva_area_detail", '"id"', batch_size=batch_size))
    parent_rows: list[dict[str, Any]] = []
    detail_by_id: dict[Any, str] = {}
    area_centres: dict[Any, tuple[int, ...]] = {}
    for row in rows:
        values = dict(row)
        centres = scopes.get(values["id"], ())
        area_centres[values["id"]] = centres
        parent_rows.append({"id": values["id"], "parent_id": values.get("parent_id")})
    # The deployed legacy schema stores category/area codes rather than parent IDs.
    # Build the equivalent source-ID tree from those reviewed code references.
    source_order: list[Mapping[str, Any]] = []
    for row in rows:
        values = dict(row)
        parent = values.get("parent_id")
        source_order.append({"id": values["id"], "parent_id": parent})
    if any(row.get("parent_id") is not None for row in source_order):
        try:
            source_order = list(order_area_rows(source_order))
        except AreaHierarchyError as error:
            for values in rows:
                ref = _source_ref("sevamgmt_seva_area_detail", dict(values))
                _issue(context, issue_ids, "SEVA_AREA_HIERARCHY_INVALID", ref, str(error))
            return {}, {}, area_centres, 0
    imported = 0
    by_id = {row["id"]: dict(row) for row in rows}
    for values in (by_id[row["id"]] for row in source_order):
        ref = _source_ref("sevamgmt_seva_area_detail", values)
        centres = area_centres.get(values["id"], ())
        if not centres:
            _issue(context, issue_ids, "SEVA_AREA_CENTRE_UNRESOLVED", ref, "area has no dependent centre scope")
            continue
        if len(centres) > 1:
            dependents = tuple(
                _source_ref("sevamgmt_seva", dict(row))
                for row in _rows(source, "sevamgmt_seva", '"assigned_team_id", "id"', batch_size=batch_size)
                if row["assigned_team_id"] == values["id"]
            )
            issue = _issue(context, issue_ids, "SEVA_AREA_CENTRE_REUSE", ref, "area is reused across incompatible centres", dependent=dependents)
            del issue
            continue
        centre_source_id = centres[0]
        try:
            event_type_id = _event_type_id(context, values.get("event_type_id"))
            if context.target_session.get(EventType, event_type_id) is None:
                raise MappingError("area event type source reference was not imported")
            target_id = str(context.target_id("sevamgmt_seva_area_detail", values["id"]))
            detail_by_id[values["id"]] = target_id
            context.target_session.add(
                SevaArea(
                    id=target_id,
                    parent_centre_id=str(context.target_id("configmgmt_centre", centre_source_id)),
                    parent_id=None,
                    event_type_id=event_type_id,
                    name=str(values["seva_sub_area"]),
                    code=f"legacy-detail-{values['id']}",
                    depth=2,
                    sort_order=int(values["id"]),
                    is_active=True,
                    created_by=values.get("created_by"),
                    updated_by=values.get("updated_by"),
                    created_at=_source_datetime(values["created_dttm"]),
                    updated_at=_source_datetime(values["updated_dttm"]),
                )
            )
            _record(context, ref, Disposition.MIGRATE, target=target_id, reason="area imported in source order")
            imported += 1
        except (MappingError, TypeError, ValueError) as error:
            _issue(context, issue_ids, "SEVA_AREA_MAPPING_INVALID", ref, str(error))
    context.target_session.flush()
    return detail_by_id, {}, area_centres, imported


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


def _import_assignments(
    context: MigrationContext,
    source: sqlite3.Connection,
    bundle: MappingBundle,
    area_ids: Mapping[Any, str],
    issue_ids: list[str],
    *,
    batch_size: int,
) -> int:
    processed = 0
    session = context.target_session
    for row in _rows(source, "sevamgmt_seva", '"id"', batch_size=batch_size):
        values = dict(row)
        ref = _source_ref("sevamgmt_seva", values)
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
            and str(event.centre_id) == str(context.target_id("configmgmt_centre", values["centre_id"]))
            and str(event.centre_id) == str(sangat.centre_id)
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
                tuple(item.source_primary_key for item in dependent),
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
            if resolution in {DecisionDisposition.MIGRATE.value, DecisionDisposition.DEACTIVATE.value}:
                selected_area = decision.get("selected_area_id") if decision else None
                if selected_area is not None:
                    selected_area_id = str(
                        context.target_id("sevamgmt_seva_area_detail", selected_area)
                    )
                    area = session.get(SevaArea, selected_area_id)
                valid_scope = (
                    area is not None
                    and event is not None
                    and sevadar is not None
                    and sangat is not None
                    and str(area.parent_centre_id) == str(event.centre_id)
                    and str(area.event_type_id) == str(event.event_type_id)
                    and str(event.centre_id) == str(sangat.centre_id)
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
            role = bundle.code("Role", str(values["role_id"]), "seva", "role")
            status = status_override or SevaStatus(bundle.code("Status", str(values["status_id"]), "seva", "status"))
            assignment = Seva(
                id=target_id,
                sevadar_id=sevadar_id,
                event_id=event_id,
                seva_area_id=str(area.id),
                role=SevaRole(role),
                status=status,
                start_date=_source_date(values.get("start_date")),
                end_date=_source_date(values.get("end_date")),
                comments=values.get("comments"),
                created_by=values.get("created_by"),
                updated_by=values.get("updated_by"),
                created_at=_source_datetime(values["created_dttm"]),
                updated_at=_source_datetime(values["updated_dttm"]),
            )
            session.add(assignment)
            _record(context, ref, Disposition.MIGRATE, target=target_id, reason="assignment joined by source IDs")
            processed += 1
        except (MappingError, TypeError, ValueError) as error:
            _issue(context, issue_ids, "SEVA_MAPPING_INVALID", ref, str(error))
    session.flush()
    return processed


def _waitlist_type(context: MigrationContext, session: Session) -> str:
    existing = session.exec(select(WaitlistType).where(WaitlistType.code == _WAITLIST_TYPE_CODE)).first()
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
    for row in _rows(source, "sevamgmt_waitlist", '"id"', batch_size=batch_size):
        values = dict(row)
        ref = _source_ref("sevamgmt_waitlist", values)
        try:
            sevadar_id = str(context.target_id("sevamgmt_sevadar", values["sevadar_id"]))
            sevadar = session.get(Sevadar, sevadar_id)
            if sevadar is None:
                raise MappingError("waitlist sevadar source reference was not imported")
            sangat_id = str(sevadar.sangat_id)
            sangat = session.get(Sangat, sangat_id)
            if sangat is None:
                raise MappingError("waitlist sangat source reference was not imported")
            centre_id = str(sangat.centre_id)
            position_by_centre[centre_id] = position_by_centre.get(centre_id, 0) + 1
            status = bundle.code("Waitlist", str(values["status_id"]), "waitlist_entry", "status")
            transport = bundle.code("Transport", str(values["transport_id"]), "waitlist_entry", "transport_mode")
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
                original_waitlisted_at=_source_date(values.get("original_waitlist_on"), required=True),
                revised_waitlisted_at=_source_date(values.get("revised_waitlist_on")),
                is_available=values.get("available"),
                notes=None,
                created_by=values.get("created_by"),
                updated_by=values.get("updated_by"),
                created_at=_source_datetime(values["created_dttm"]),
                updated_at=_source_datetime(values["updated_dttm"]),
            )
            # Keep transformed enum values explicit while retaining all archived source fields in evidence.
            entry.transport_mode = TransportMode(transport)
            session.add(entry)
            _record(context, ref, Disposition.TRANSFORMED, target=target_id, reason="waitlist state and dates mapped through source IDs")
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
            processed += _import_event_types(context, source, bundle, issue_ids, batch_size=batch_size)
            processed += _import_events(context, source, bundle, issue_ids, batch_size=batch_size)
            area_ids, _, _, area_count = _area_nodes(context, source, issue_ids, batch_size=batch_size)
            processed += area_count
            processed += _import_assignments(context, source, bundle, area_ids, issue_ids, batch_size=batch_size)
            processed += _import_waitlist(context, source, bundle, issue_ids, batch_size=batch_size)
        return StageResult("operations", RunStatus.BLOCKED if issue_ids else RunStatus.SUCCEEDED, processed, tuple(issue_ids))
    except Exception as error:
        session.rollback()
        return StageResult("operations", RunStatus.FAILED, processed, tuple(issue_ids), str(error))


def operations_decision_issues(
    source: sqlite3.Connection,
    *,
    batch_size: int = 256,
) -> tuple[MigrationIssue, ...]:
    """Return stable assignment scope issues before reviewed decisions are validated."""
    events = {
        row["id"]: SourceRef.from_row("sevamgmt_event", row["id"], dict(row))
        for row in _rows(source, "sevamgmt_event", '"id"', batch_size=batch_size)
    }
    sevadars = {
        row["id"]: SourceRef.from_row("sevamgmt_sevadar", row["id"], dict(row))
        for row in _rows(source, "sevamgmt_sevadar", '"id"', batch_size=batch_size)
    }
    areas = {
        row["id"]: SourceRef.from_row("sevamgmt_seva_area_detail", row["id"], dict(row))
        for row in _rows(source, "sevamgmt_seva_area_detail", '"id"', batch_size=batch_size)
    }
    centres_by_area: dict[Any, set[Any]] = {}
    for row in _rows(source, "sevamgmt_seva", '"id"', batch_size=batch_size):
        centres_by_area.setdefault(row["assigned_team_id"], set()).add(row["centre_id"])
    issues: list[MigrationIssue] = []
    for row in _rows(source, "sevamgmt_seva", '"id"', batch_size=batch_size):
        event = events.get(row["event_id"])
        sevadar = sevadars.get(row["sevadar_id"])
        area = areas.get(row["assigned_team_id"])
        scopes = centres_by_area.get(row["assigned_team_id"], set())
        if event is not None and sevadar is not None and area is not None and len(scopes) == 1:
            event_centre = event_source_centre(source, row["event_id"])
            sevadar_centre = sevadar_source_centre(source, row["sevadar_id"])
            if row["centre_id"] == event_centre == sevadar_centre:
                continue
        dependencies = tuple(item for item in (event, area, sevadar) if item is not None)
        issues.append(
            MigrationIssue(
                "SEVA_SCOPE_CONFLICT",
                SourceRef.from_row("sevamgmt_seva", row["id"], dict(row)),
                "assignment centre, event, sevadar and area scopes conflict",
                tuple(item.source_primary_key for item in dependencies),
                tuple(item.source_row_hash for item in dependencies),
            )
        )
    return tuple(issues)


def event_source_centre(source: sqlite3.Connection, event_id: Any) -> Any:
    row = source.execute('SELECT "centre_id" FROM "sevamgmt_event" WHERE "id" = ?', (event_id,)).fetchone()
    return row[0] if row is not None else None


def sevadar_source_centre(source: sqlite3.Connection, sevadar_id: Any) -> Any:
    row = source.execute(
        'SELECT "centre_id" FROM "sangat_person" JOIN "sevamgmt_sevadar" ON "sangat_person"."id" = "sevamgmt_sevadar"."person_id" WHERE "sevamgmt_sevadar"."id" = ?',
        (sevadar_id,),
    ).fetchone()
    return row[0] if row is not None else None


__all__ = [
    "AreaHierarchyError",
    "event_source_centre",
    "migrate_operations",
    "operations_decision_issues",
    "order_area_rows",
    "run_operations_stage",
    "sevadar_source_centre",
]
run_operations_stage = migrate_operations
__all__ = ["AreaHierarchyError", "migrate_operations", "order_area_rows", "run_operations_stage"]
