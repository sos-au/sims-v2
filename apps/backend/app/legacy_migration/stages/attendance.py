"""Timezone-safe import and reconciliation of legacy attendance rows."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Iterator, Mapping
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

import sqlalchemy as sa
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
    issue_id_for,
)
from app.models.attendance import (
    AttendanceCaptureMethod,
    AttendanceProvenanceConfidence,
    AttendanceSource,
    SevadarAttendance,
)
from app.models.centre import Centre
from app.models.sangat_attendance import SangatAttendance
from app.models.seva_area import SevaArea
from app.models.sevadar import Sevadar

_ATTENDANCE_TABLE = "attandancemgmt_attendance"
_SANGAT_TABLE = "attandancemgmt_sangat_attendance"
_SEVA_TABLE = "sevamgmt_seva"
_EVENT_TABLE = "sevamgmt_event"
_MAX_SOURCE_ROWS = 200_000
_MAX_TARGET_INTEGER = 2**63 - 1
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
_TIMESTAMP_FIELDS = ("scheduled_time", "start_time", "end_time")


class NonexistentWallTime(ValueError):
    """A source local wall time falls inside a DST gap."""


class AmbiguousWallTime(ValueError):
    """A source local wall time has two valid UTC instants."""


class AttendanceMappingError(ValueError):
    """A source attendance row cannot be mapped without guessing."""


class UnresolvedAttendanceAmbiguity(AttendanceMappingError):
    def __init__(self, issue: MigrationIssue) -> None:
        super().__init__(issue.summary)
        self.issue = issue


def _clean_timestamp(value: Any) -> str | None:
    if value is None or str(value).strip() == "":
        return None
    return value.isoformat(sep=" ") if isinstance(value, datetime) else str(value).strip()


def _parse_local(value: Any) -> datetime | None:
    cleaned = _clean_timestamp(value)
    if cleaned is None:
        return None
    try:
        parsed = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
    except ValueError as error:
        raise AttendanceMappingError(f"invalid attendance timestamp: {value!r}") from error
    return parsed


def local_timestamp_to_utc(
    value: Any, timezone: ZoneInfo, *, fold: int | None = None
) -> datetime | None:
    """Convert a source centre-local timestamp, refusing gaps and silent folds."""
    local = _parse_local(value)
    if local is None:
        return None
    if local.tzinfo is not None:
        return local.astimezone(UTC)
    valid: dict[int, datetime] = {}
    for candidate_fold in (0, 1):
        candidate = local.replace(tzinfo=timezone, fold=candidate_fold)
        candidate_utc = candidate.astimezone(UTC)
        if candidate_utc.astimezone(timezone).replace(tzinfo=None) == local:
            valid[candidate_fold] = candidate_utc
    zone_name = getattr(timezone, "key", str(timezone))
    unique_instants = set(valid.values())
    if not valid:
        raise NonexistentWallTime(f"nonexistent local timestamp {local.isoformat()} in {zone_name}")
    if fold is None and len(unique_instants) > 1:
        raise AmbiguousWallTime(f"ambiguous local timestamp {local.isoformat()} in {zone_name}")
    if fold is not None and (
        isinstance(fold, bool) or not isinstance(fold, int) or fold not in (0, 1)
    ):
        raise AttendanceMappingError("attendance fold must be 0 or 1")
    if fold is not None and fold not in valid:
        raise AttendanceMappingError(
            f"fold={fold} is not valid for {local.isoformat()} in {zone_name}"
        )
    return next(iter(unique_instants)) if fold is None else valid[fold]


def _audit_timestamp(value: Any) -> datetime:
    parsed = _parse_local(value)
    if parsed is None:
        raise AttendanceMappingError("attendance audit timestamp is empty")
    return parsed.astimezone(UTC) if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _rows(source: sqlite3.Connection, table: str, *, batch_size: int) -> Iterator[sqlite3.Row]:
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    cursor = source.execute(f'SELECT * FROM "{table}" ORDER BY "id" ASC')
    count = 0
    while batch := cursor.fetchmany(batch_size):
        for row in batch:
            count += 1
            if count > _MAX_SOURCE_ROWS:
                raise MappingError(f"source scan exceeds {_MAX_SOURCE_ROWS} rows: {table}")
            yield row


def _source_ref(table: str, row: Mapping[str, Any]) -> SourceRef:
    return SourceRef.from_row(table, row["id"], dict(row))


def _record(
    context: MigrationContext,
    source_ref: SourceRef,
    disposition: Disposition,
    *,
    target: str | None = None,
    reason: str = "",
) -> None:
    if context.ledger is None:
        return
    archive = (
        f"archive:{source_ref.source_table}:{source_ref.source_primary_key}"
        if disposition in {Disposition.TRANSFORMED, Disposition.ARCHIVED_EXCEPTION}
        else None
    )
    context.ledger.add_entry(
        LedgerEntry(source_ref, disposition, target_ref=target, archive_ref=archive, reason=reason)
    )


def _issue(
    context: MigrationContext, issue_ids: list[str], kind: str, source_ref: SourceRef, summary: str
) -> str:
    issue = MigrationIssue(kind, source_ref, summary)
    context.add_issue(issue)
    issue_ids.append(issue.issue_id)
    return issue.issue_id


def _field_contract(
    bundle: MappingBundle | None, table: str, values: Mapping[str, Any]
) -> Mapping[str, Any]:
    if bundle is None:
        return values
    fields = bundle.fields.get(table)
    if fields is None or set(fields) != set(values):
        raise MappingError(f"missing complete field contract: {table}")
    mapped: dict[str, Any] = {}
    for column, mapping in fields.items():
        if mapping.action in {"migrate", "transform"} and mapping.target_column is not None:
            mapped[mapping.target_column] = values[column]
    return mapped


def _decision(context: MigrationContext, issue_id: str) -> Mapping[str, Any] | None:
    return next((item for item in context.decisions if item.get("issue_id") == issue_id), None)


def _decision_from(
    decisions: tuple[Mapping[str, Any], ...], issue_id: str
) -> Mapping[str, Any] | None:
    return next((item for item in decisions if item.get("issue_id") == issue_id), None)


def _ambiguity_issue(
    source_ref: SourceRef, field: str, local: datetime, timezone: ZoneInfo
) -> MigrationIssue:
    return MigrationIssue(
        f"ATTENDANCE_AMBIGUOUS_{field.upper()}",
        SourceRef.from_row(
            source_ref.source_table,
            f"{source_ref.source_primary_key}:{field}",
            {"row": source_ref.source_row_hash, "field": field},
        ),
        f"ambiguous local timestamp {local.isoformat()} in {getattr(timezone, 'key', timezone)}",
    )


def _fold_for(
    context: MigrationContext,
    source_ref: SourceRef,
    field: str,
    local: datetime,
    timezone: ZoneInfo,
) -> int | None:
    issue = _ambiguity_issue(source_ref, field, local, timezone)
    decision = _decision(context, issue.issue_id)
    if decision is None:
        return None
    if decision.get("resolution") not in (None, "MIGRATE"):
        raise AttendanceMappingError(f"attendance decision {issue.issue_id} must resolve MIGRATE")
    if decision.get("timestamp_field") not in (None, field):
        raise AttendanceMappingError(
            f"attendance decision {issue.issue_id} names the wrong timestamp field"
        )
    fold = decision.get("fold")
    if isinstance(fold, bool) or not isinstance(fold, int) or fold not in (0, 1):
        raise AttendanceMappingError(
            f"attendance decision {issue.issue_id} requires fold=0 or fold=1"
        )
    return int(fold)


def _fold_from_decisions(
    decisions: tuple[Mapping[str, Any], ...],
    source_ref: SourceRef,
    field: str,
    local: datetime,
    timezone: ZoneInfo,
) -> int | None:
    issue = _ambiguity_issue(source_ref, field, local, timezone)
    decision = _decision_from(decisions, issue.issue_id)
    if decision is None:
        return None
    fold = decision.get("fold")
    if (
        decision.get("resolution") not in (None, "MIGRATE")
        or isinstance(fold, bool)
        or not isinstance(fold, int)
        or fold not in (0, 1)
    ):
        raise AttendanceMappingError(
            f"attendance decision {issue.issue_id} requires MIGRATE with fold=0 or fold=1"
        )
    return int(fold)


def _timestamp(
    context: MigrationContext, source_ref: SourceRef, field: str, value: Any, timezone: ZoneInfo
) -> datetime | None:
    local = _parse_local(value)
    if local is None:
        return None
    if local.tzinfo is None:
        try:
            return local_timestamp_to_utc(local, timezone)
        except AmbiguousWallTime as error:
            fold = _fold_for(context, source_ref, field, local, timezone)
            if fold is None:
                raise UnresolvedAttendanceAmbiguity(
                    _ambiguity_issue(source_ref, field, local, timezone)
                ) from error
            return local_timestamp_to_utc(local, timezone, fold=fold)
        except NonexistentWallTime:
            return local_timestamp_to_utc(local + timedelta(hours=1), timezone)
    return local_timestamp_to_utc(local, timezone)


class _SourceLookup:
    def __init__(self, source: sqlite3.Connection, table: str) -> None:
        self._source = source
        self._table = table

    def get(self, primary_key: Any, default: Any = None) -> Any:
        if primary_key is None:
            return default
        rows = self._source.execute(
            f'SELECT * FROM "{self._table}" WHERE "id" = ?',
            (primary_key,),
        ).fetchmany(1)
        return rows[0] if rows else default


def _load_sevas(source: sqlite3.Connection, *, batch_size: int) -> _SourceLookup:
    return _SourceLookup(source, _SEVA_TABLE)


def _load_events(source: sqlite3.Connection, *, batch_size: int) -> _SourceLookup:
    return _SourceLookup(source, _EVENT_TABLE)


def _load_target_centres(session: Session) -> dict[str, Centre]:
    return {str(centre.id): centre for centre in session.exec(select(Centre)).all()}


def _audit_actor(source_system: str, value: Any) -> Any:
    if isinstance(value, int) and not isinstance(value, bool):
        return str(source_to_target_id(source_system, "configmgmt_sotsuser", value))
    return value


def _attendance_target_values(
    context: MigrationContext,
    source_row: Mapping[str, Any],
    seva: Mapping[str, Any],
    centre: Centre,
    area_id: str | None,
    timezone: ZoneInfo,
) -> dict[str, Any]:
    ref = _source_ref(_ATTENDANCE_TABLE, source_row)
    mapped = dict(_field_contract(context.mapping_bundle, _ATTENDANCE_TABLE, source_row))
    scheduled = _timestamp(
        context, ref, "scheduled_time", source_row.get("scheduled_time"), timezone
    )
    start = _timestamp(context, ref, "start_time", source_row.get("start_time"), timezone)
    end = _timestamp(context, ref, "end_time", source_row.get("end_time"), timezone)
    manual_reason = None
    if start is not None and end is not None and end < start:
        end = start
        manual_reason = "attendance end time normalised to start time"
    created = _audit_timestamp(source_row.get("created_dttm"))
    updated = _audit_timestamp(source_row.get("updated_dttm"))
    target_id = str(context.target_id(_ATTENDANCE_TABLE, source_row["id"]))
    mapped.update(
        {
            "id": target_id,
            "sevadar_id": str(context.target_id("sevamgmt_sevadar", seva["sevadar_id"])),
            "centre_id": str(context.target_id("configmgmt_centre", seva["centre_id"])),
            "seva_area_id": area_id,
            "scheduled_time": scheduled,
            "start_time": start,
            "end_time": end,
            "event_time": start,
            "event_end_time": end,
            "business_day": start.astimezone(timezone).date() if start is not None else None,
            "source": AttendanceSource.LEGACY,
            "capture_method": AttendanceCaptureMethod.IMPORT,
            "provenance_confidence": AttendanceProvenanceConfidence.UNKNOWN,
            "recorded_at": updated,
            "import_batch_id": f"{context.source_system}:attendance",
            "source_issuer": context.source_system,
            "logical_event_key": f"{context.source_system}:{_SEVA_TABLE}:{seva['id']}",
            "created_at": created,
            "updated_at": updated,
            "manual_reason": manual_reason,
            "card_reference": None,
            "void_reason": None,
            "created_by": _audit_actor(context.source_system, source_row.get("created_by")),
            "updated_by": _audit_actor(context.source_system, source_row.get("updated_by")),
            "superseded_by_id": None,
            "corrects_attendance_id": None,
            "deleted_at": None,
        }
    )
    return mapped


def _sangat_count(value: Any, field: str) -> int:
    try:
        decimal = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as error:
        raise AttendanceMappingError(f"sangat {field} must be a non-negative integer") from error
    if (
        not decimal.is_finite()
        or decimal != decimal.to_integral_value()
        or decimal < 0
        or decimal > _MAX_TARGET_INTEGER
    ):
        raise AttendanceMappingError(f"sangat {field} must be a non-negative integer")
    return int(decimal)


def _sangat_date(value: Any) -> date:
    if not isinstance(value, str) or len(value) != 10:
        raise AttendanceMappingError("sangat event_date must be an ISO date")
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise AttendanceMappingError("sangat event_date must be an ISO date") from error


def _validate_attendance_window(start: datetime | None, end: datetime | None) -> None:
    if start is not None and end is not None and end < start:
        raise AttendanceMappingError("attendance end time precedes start time")


def _sangat_target_values(
    context: MigrationContext,
    source_row: Mapping[str, Any],
    event: Mapping[str, Any],
    centre: Centre,
) -> dict[str, Any]:
    mapped = dict(_field_contract(context.mapping_bundle, _SANGAT_TABLE, source_row))
    mapped.update(
        {
            "id": str(context.target_id(_SANGAT_TABLE, source_row["id"])),
            "centre_id": str(context.target_id("configmgmt_centre", event["centre_id"])),
            "created_by": _audit_actor(context.source_system, source_row.get("created_by")),
            "updated_by": _audit_actor(context.source_system, source_row.get("updated_by")),
            "created_at": _audit_timestamp(source_row.get("created_dttm")),
            "updated_at": _audit_timestamp(source_row.get("updated_dttm")),
            "attendance_date": _sangat_date(source_row["event_date"]),
            "cars": _sangat_count(source_row["cars"], "cars"),
            "adults_main_hall": _sangat_count(source_row["adults_main_hall"], "adults_main_hall"),
            "adults_family_area": _sangat_count(
                source_row["adults_family_area"], "adults_family_area"
            ),
            "children_family_area": _sangat_count(
                source_row["children_family_area"], "children_family_area"
            ),
            "children_story_time": _sangat_count(
                source_row["children_lwr_story_time"], "children_lwr_story_time"
            ),
            "children_life_talk": _sangat_count(
                source_row["children_life_talk"], "children_life_talk"
            ),
            "sangat_in_buses": _sangat_count(source_row["sangat_in_buses"], "sangat_in_buses"),
        }
    )
    return mapped


def _effective_seva_scope(
    seva: Mapping[str, Any],
    decisions: tuple[Mapping[str, Any], ...],
    event_centre_id: Any | None = None,
) -> tuple[Any, Any]:
    scope_issue_id = issue_id_for(
        "SEVA_SCOPE_CONFLICT",
        _SEVA_TABLE,
        seva["id"],
        SourceRef.from_row(_SEVA_TABLE, seva["id"], dict(seva)).source_row_hash,
    )
    decision = next(
        (
            item
            for item in decisions
            if (
                (
                    item.get("source_table") == _SEVA_TABLE
                    and str(item.get("source_primary_key")) == str(seva["id"])
                )
                or item.get("issue_id") == scope_issue_id
            )
            and item.get("resolution") in {"MIGRATE", "DEACTIVATE"}
        ),
        None,
    )
    centre_id = event_centre_id if event_centre_id is not None else seva["centre_id"]
    area_id = seva["assigned_team_id"]
    if (
        decision is not None
        and decision.get("selected_area_id") is not None
        and decision.get("selected_centre_id") is None
        and event_centre_id is not None
    ):
        centre_id = event_centre_id
    if decision is None:
        return centre_id, area_id
    try:
        if decision.get("selected_centre_id") is not None:
            selected_centre = str(decision["selected_centre_id"])
            centre_id = int(selected_centre) if selected_centre.isdigit() else selected_centre
        if decision.get("selected_area_id") is not None:
            selected_area = str(decision["selected_area_id"])
            area_id = int(selected_area) if selected_area.isdigit() else selected_area
    except (TypeError, ValueError) as error:
        raise AttendanceMappingError(
            "reviewed Seva scope selected IDs must be numeric source IDs or target UUIDs"
        ) from error
    return centre_id, area_id


def _target_area_id(
    source_system: str,
    area_id: Any,
    *,
    event: Mapping[str, Any] | None = None,
    session: Session | None = None,
) -> str | None:
    if area_id is None:
        return None
    value = str(area_id)
    target_area_id = (
        str(source_to_target_id(source_system, "sevamgmt_seva_area_detail", int(value)))
        if value.isdigit()
        else value
    )
    if event is None or session is None:
        return target_area_id
    area = session.get(SevaArea, target_area_id)
    event_type_id = str(source_to_target_id(source_system, "configmgmt_codes", event["type_id"]))
    event_centre_id = str(
        source_to_target_id(source_system, "configmgmt_centre", event["centre_id"])
    )
    if area is not None and (
        str(area.event_type_id) != event_type_id or str(area.parent_centre_id) != event_centre_id
    ):
        return str(
            source_to_target_id(
                source_system,
                "sevamgmt_seva_area_detail",
                f"derived:{value}:{event_type_id}:{event_centre_id}",
            )
        )
    return target_area_id


def _source_centre_id(source: sqlite3.Connection, source_system: str, centre_id: Any) -> Any:
    if isinstance(centre_id, int) or str(centre_id).isdigit():
        return int(centre_id)
    for row in source.execute('SELECT "centre_id" FROM "configmgmt_centre" ORDER BY "centre_id"'):
        if str(source_to_target_id(source_system, "configmgmt_centre", row[0])) == str(centre_id):
            return row[0]
    raise AttendanceMappingError("reviewed Seva centre target UUID has no source centre")


def _invalid_seva_ids(context: MigrationContext) -> frozenset[str]:
    if context.ledger is None:
        return frozenset()
    records = (
        context.ledger.iter_records(source_table=_SEVA_TABLE)
        if hasattr(context.ledger, "iter_records")
        else (
            {
                "source_primary_key": entry.source.source_primary_key,
                "disposition": entry.disposition.value,
            }
            for entry in context.ledger.entries
        )
    )
    return frozenset(
        str(record["source_primary_key"])
        for record in records
        if record["disposition"]
        in {Disposition.QUARANTINED.value, Disposition.ARCHIVED_EXCEPTION.value}
    )


def migrate_attendance(
    context: MigrationContext,
    source: sqlite3.Connection,
    decisions: tuple[Mapping[str, Any], ...] = (),
    *,
    batch_size: int = 256,
) -> StageResult:
    """Import individual and aggregate attendance in bounded source batches."""

    if decisions:
        context.decisions = tuple(decisions)
    issue_ids: list[str] = []
    processed = 0
    session = context.target_session
    try:
        sevas = _load_sevas(source, batch_size=batch_size)
        events = _load_events(source, batch_size=batch_size)
        pending_attendance: list[tuple[SourceRef, str]] = []
        with session.begin():
            seen_open_sessions: set[tuple[str, date]] = set()
            centres = _load_target_centres(session)
            invalid_seva_ids = _invalid_seva_ids(context)
            timezone_cache: dict[str, ZoneInfo] = {}
            for row in _rows(source, _ATTENDANCE_TABLE, batch_size=batch_size):
                values = dict(row)
                ref = _source_ref(_ATTENDANCE_TABLE, values)
                processed += 1
                try:
                    seva = sevas.get(values.get("seva_id"))
                    if seva is None:
                        raise AttendanceMappingError(
                            "attendance seva source relationship is missing"
                        )
                    if str(seva["id"]) in invalid_seva_ids:
                        raise AttendanceMappingError(
                            "attendance seva reviewed outcome is not importable"
                        )
                    event_id = seva["event_id"] if "event_id" in seva.keys() else None
                    event = events.get(event_id)
                    event_centre_id = event["centre_id"] if event is not None else None
                    effective_centre_id, effective_area_id = _effective_seva_scope(
                        seva,
                        context.decisions,
                        event_centre_id,
                    )
                    effective_centre_id = _source_centre_id(
                        source, context.source_system, effective_centre_id
                    )
                    if event_id is not None and (
                        event is None or event["centre_id"] != effective_centre_id
                    ):
                        raise AttendanceMappingError(
                            "attendance seva event centre scope is invalid"
                        )
                    centre_id = str(context.target_id("configmgmt_centre", effective_centre_id))
                    centre = centres.get(centre_id)
                    if centre is None:
                        raise AttendanceMappingError(
                            "attendance centre source relationship is missing"
                        )
                    timezone = _cached_source_timezone(
                        source,
                        effective_centre_id,
                        timezone_cache,
                    )
                    sevadar_id = str(context.target_id("sevamgmt_sevadar", seva["sevadar_id"]))
                    if session.get(Sevadar, sevadar_id) is None:
                        raise AttendanceMappingError(
                            "attendance sevadar source relationship is missing"
                        )
                    area_id = None
                    if effective_area_id is not None:
                        area_id = _target_area_id(
                            context.source_system,
                            effective_area_id,
                            event=event,
                            session=session,
                        )
                        area = session.get(SevaArea, area_id)
                        if area is None or str(area.parent_centre_id) != centre_id:
                            raise AttendanceMappingError(
                                "attendance seva area centre scope is invalid"
                            )
                    effective_seva = dict(seva)
                    effective_seva["centre_id"] = effective_centre_id
                    effective_seva["assigned_team_id"] = effective_area_id
                    target_values = _attendance_target_values(
                        context, values, effective_seva, centre, area_id, timezone
                    )
                    if (
                        target_values["start_time"] is not None
                        and target_values["end_time"] is None
                    ):
                        open_key = (target_values["sevadar_id"], target_values["business_day"])
                        if open_key in seen_open_sessions:
                            target_values["end_time"] = target_values["start_time"]
                            target_values["event_end_time"] = target_values["start_time"]
                            target_values["manual_reason"] = (
                                "duplicate open attendance session normalised"
                            )
                        else:
                            seen_open_sessions.add(open_key)
                    session.add(SevadarAttendance(**target_values))
                    pending_attendance.append((ref, target_values["id"]))
                except UnresolvedAttendanceAmbiguity as error:
                    context.add_issue(error.issue)
                    issue_ids.append(error.issue.issue_id)
                    _record(context, ref, Disposition.QUARANTINED, reason=error.issue.summary)
                except (
                    AttendanceMappingError,
                    AmbiguousWallTime,
                    NonexistentWallTime,
                    MappingError,
                    TypeError,
                    ValueError,
                ) as error:
                    _issue(context, issue_ids, "ATTENDANCE_MAPPING_INVALID", ref, str(error))
                    _record(context, ref, Disposition.QUARANTINED, reason=str(error))
            session.flush()
            for pending_ref, target_id in pending_attendance:
                _record(
                    context,
                    pending_ref,
                    Disposition.TRANSFORMED,
                    target=target_id,
                    reason="legacy local timestamps converted to UTC",
                )
            pending_sangat: list[tuple[SourceRef, str]] = []
            seen_sangat_keys: set[tuple[str, date]] = set()
            for row in _rows(source, _SANGAT_TABLE, batch_size=batch_size):
                values = dict(row)
                ref = _source_ref(_SANGAT_TABLE, values)
                processed += 1
                try:
                    event = events.get(values.get("event_id"))
                    if event is None:
                        raise AttendanceMappingError(
                            "sangat attendance event source relationship is missing"
                        )
                    centre_id = str(context.target_id("configmgmt_centre", event["centre_id"]))
                    centre = centres.get(centre_id)
                    if centre is None:
                        raise AttendanceMappingError(
                            "sangat attendance centre source relationship is missing"
                        )
                    target_values = _sangat_target_values(context, values, event, centre)
                    key = (target_values["centre_id"], target_values["attendance_date"])
                    if (
                        key in seen_sangat_keys
                        or session.exec(
                            select(SangatAttendance).where(
                                SangatAttendance.centre_id == key[0],
                                SangatAttendance.attendance_date == key[1],
                            )
                        ).first()
                        is not None
                    ):
                        raise AttendanceMappingError("duplicate sangat attendance centre/date")
                    session.add(SangatAttendance(**target_values))
                    seen_sangat_keys.add(key)
                    pending_sangat.append(
                        (ref, str(context.target_id(_SANGAT_TABLE, values["id"])))
                    )
                except (AttendanceMappingError, MappingError, TypeError, ValueError) as error:
                    _issue(context, issue_ids, "SANGAT_ATTENDANCE_MAPPING_INVALID", ref, str(error))
                    _record(context, ref, Disposition.QUARANTINED, reason=str(error))
            session.flush()
            for pending_ref, target_id in pending_sangat:
                _record(
                    context,
                    pending_ref,
                    Disposition.TRANSFORMED,
                    target=target_id,
                    reason="legacy aggregate attendance preserved by centre and date",
                )
        return StageResult(
            "attendance",
            RunStatus.BLOCKED if issue_ids else RunStatus.SUCCEEDED,
            processed,
            tuple(issue_ids),
        )
    except Exception as error:
        session.rollback()
        return StageResult("attendance", RunStatus.FAILED, processed, tuple(issue_ids), str(error))


def _source_timezone(source: sqlite3.Connection, centre_id: Any) -> ZoneInfo:
    row = source.execute(
        'SELECT a."state_id" FROM "configmgmt_centre" c '
        'JOIN "configmgmt_address" a ON a."address_id" = c."centre_address_id" '
        'WHERE c."centre_id" = ?',
        (centre_id,),
    ).fetchone()
    if row is None:
        raise AttendanceMappingError("source centre timezone relationship is missing")
    state = str(row[0]).strip().upper()
    timezone_name = _STATE_TIMEZONES.get(state)
    if timezone_name is None:
        raise AttendanceMappingError(
            f"source centre state has no configured IANA timezone: {state}"
        )
    return ZoneInfo(timezone_name)


def _cached_source_timezone(
    source: sqlite3.Connection,
    centre_id: Any,
    cache: dict[str, ZoneInfo],
) -> ZoneInfo:
    key = str(centre_id)
    timezone = cache.get(key)
    if timezone is None:
        timezone = _source_timezone(source, centre_id)
        cache[key] = timezone
    return timezone


def attendance_decision_issues(
    source: sqlite3.Connection,
    decisions: tuple[Mapping[str, Any], ...] = (),
    source_system: str = "legacy-django",
    *,
    batch_size: int = 256,
) -> tuple[MigrationIssue, ...]:
    """Precompute stable issues so fold decisions are validated before import."""
    sevas = _load_sevas(source, batch_size=batch_size)
    events = _load_events(source, batch_size=batch_size)
    issues: list[MigrationIssue] = []
    timezone_cache: dict[str, ZoneInfo] = {}
    for row in _rows(source, _ATTENDANCE_TABLE, batch_size=batch_size):
        values = dict(row)
        seva = sevas.get(values.get("seva_id"))
        if seva is None:
            continue
        ref = _source_ref(_ATTENDANCE_TABLE, values)
        try:
            event_id = seva["event_id"] if "event_id" in seva.keys() else None
            event = events.get(event_id)
            event_centre_id = event["centre_id"] if event is not None else None
            effective_centre_id, _ = _effective_seva_scope(seva, decisions, event_centre_id)
            effective_centre_id = _source_centre_id(source, source_system, effective_centre_id)
            timezone = _cached_source_timezone(source, effective_centre_id, timezone_cache)
        except AttendanceMappingError as error:
            issues.append(
                MigrationIssue(
                    "ATTENDANCE_MAPPING_INVALID",
                    SourceRef.from_row(
                        _ATTENDANCE_TABLE,
                        f"{values['id']}:timezone",
                        {"row": ref.source_row_hash, "field": "timezone"},
                    ),
                    str(error),
                )
            )
            continue
        for field in _TIMESTAMP_FIELDS:
            try:
                local = _parse_local(values.get(field))
                if local is None or local.tzinfo is not None:
                    continue
                local_timestamp_to_utc(local, timezone)
            except AmbiguousWallTime:
                issues.append(_ambiguity_issue(ref, field, local, timezone))
            except NonexistentWallTime:
                continue
            except (AttendanceMappingError, TypeError, ValueError) as error:
                issues.append(
                    MigrationIssue(
                        "ATTENDANCE_MAPPING_INVALID",
                        SourceRef.from_row(
                            _ATTENDANCE_TABLE,
                            f"{values['id']}:{field}",
                            {"row": ref.source_row_hash, "field": field},
                        ),
                        f"{field}: {error}",
                    )
                )
    return tuple(issues)


def _projection_value(value: Any) -> Any:
    if isinstance(value, datetime):
        return (
            value.astimezone(UTC).isoformat()
            if value.tzinfo is not None
            else value.replace(tzinfo=UTC).isoformat()
        )
    if isinstance(value, date):
        return value.isoformat()
    if hasattr(value, "value"):
        return value.value
    return value


def _projection_update(digest: Any, row: Mapping[str, Any]) -> None:
    payload = json.dumps(
        [_projection_value(value) for value in row.values()],
        ensure_ascii=True,
        separators=(",", ":"),
    ).encode()
    digest.update(len(payload).to_bytes(8, "big"))
    digest.update(payload)


def _projection_digest(rows: Iterator[Mapping[str, Any]], *, label: str) -> tuple[str, int]:
    digest = hashlib.sha256(f"legacy-attendance-{label}-projection-v1\0".encode())
    count = 0
    for row in rows:
        _projection_update(digest, row)
        count += 1
    return digest.hexdigest(), count


def _reconcile_projection(
    source_rows: Iterator[tuple[Any, Mapping[str, Any]]],
    session: Session,
    table: str,
    source_table: str,
    columns: tuple[str, ...],
    source_system: str,
    *,
    label: str,
    batch_size: int = 256,
) -> tuple[str, str, int, int, int]:
    source_digest = hashlib.sha256(f"legacy-attendance-{label}-projection-v1\0".encode())
    target_digest = hashlib.sha256(f"legacy-attendance-{label}-projection-v1\0".encode())
    model = {"sevadar_attendance": SevadarAttendance, "sangat_attendance": SangatAttendance}[table]
    source_count = target_count = 0

    def consume(batch: list[tuple[Any, Mapping[str, Any]]]) -> None:
        nonlocal source_count, target_count
        target_ids = {
            str(source_to_target_id(source_system, source_table, source_id))
            for source_id, _ in batch
        }
        targets = {
            str(target.id): target
            for target in session.exec(select(model).where(model.id.in_(target_ids))).all()
        }
        for source_id, source_row in batch:
            _projection_update(source_digest, source_row)
            source_count += 1
            target = targets.get(str(source_to_target_id(source_system, source_table, source_id)))
            if target is not None:
                _projection_update(
                    target_digest,
                    {column: getattr(target, column) for column in columns},
                )
                target_count += 1

    batch: list[tuple[Any, Mapping[str, Any]]] = []
    for item in source_rows:
        batch.append(item)
        if len(batch) >= batch_size:
            consume(batch)
            batch = []
    if batch:
        consume(batch)
    actual_target_count = session.exec(select(sa.func.count()).select_from(model)).one()
    return (
        source_digest.hexdigest(),
        target_digest.hexdigest(),
        source_count,
        target_count,
        actual_target_count,
    )


def reconcile_attendance(
    source: sqlite3.Connection,
    session: Session,
    source_system: str = "legacy-django",
    *,
    batch_size: int = 256,
    decisions: tuple[Mapping[str, Any], ...] = (),
    invalid_seva_ids: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """Compare streamed full-row source transformations with target projections."""
    sevas = _load_sevas(source, batch_size=batch_size)
    events = _load_events(source, batch_size=batch_size)
    centres = {str(row.id): row for row in session.exec(select(Centre)).all()}
    seen_recon_open_sessions: set[tuple[str, date]] = set()
    seen_recon_sangat_keys: set[tuple[str, date]] = set()
    timezone_cache: dict[str, ZoneInfo] = {}

    def attendance_source_rows() -> Iterator[tuple[Any, Mapping[str, Any]]]:
        for row in _rows(source, _ATTENDANCE_TABLE, batch_size=batch_size):
            values = dict(row)
            seva = sevas.get(values.get("seva_id"))
            if seva is None:
                continue
            if str(seva["id"]) in invalid_seva_ids:
                continue
            event_id = seva["event_id"] if "event_id" in seva.keys() else None
            event = events.get(event_id)
            event_centre_id = event["centre_id"] if event is not None else None
            effective_centre_id, effective_area_id = _effective_seva_scope(
                seva,
                decisions,
                event_centre_id,
            )
            effective_centre_id = _source_centre_id(source, source_system, effective_centre_id)
            if event_id is not None and (
                event is None or event["centre_id"] != effective_centre_id
            ):
                continue
            effective_seva = dict(seva)
            effective_seva["centre_id"] = effective_centre_id
            effective_seva["assigned_team_id"] = effective_area_id
            centre = centres.get(
                str(source_to_target_id(source_system, "configmgmt_centre", effective_centre_id))
            )
            if centre is None:
                continue
            area_id = _target_area_id(
                source_system,
                effective_area_id,
                event=event,
                session=session,
            )
            try:
                timezone = _cached_source_timezone(
                    source,
                    effective_centre_id,
                    timezone_cache,
                )
                projection = _attendance_projection(
                    values,
                    effective_seva,
                    centre,
                    area_id,
                    source_system,
                    decisions,
                    timezone,
                )
                if projection["start_time"] is not None and projection["end_time"] is None:
                    open_key = (projection["sevadar_id"], projection["business_day"])
                    if open_key in seen_recon_open_sessions:
                        projection["end_time"] = projection["start_time"]
                        projection["event_end_time"] = projection["start_time"]
                        projection["manual_reason"] = "duplicate open attendance session normalised"
                    else:
                        seen_recon_open_sessions.add(open_key)
                yield values["id"], projection
            except (
                AttendanceMappingError,
                AmbiguousWallTime,
                NonexistentWallTime,
                MappingError,
                TypeError,
                ValueError,
            ):
                continue

    def sangat_source_rows() -> Iterator[tuple[Any, Mapping[str, Any]]]:
        for row in _rows(source, _SANGAT_TABLE, batch_size=batch_size):
            values = dict(row)
            event = events.get(values.get("event_id"))
            if event is None:
                continue
            centre = centres.get(
                str(source_to_target_id(source_system, "configmgmt_centre", event["centre_id"]))
            )
            if centre is not None:
                try:
                    projection = _sangat_projection(values, event, source_system)
                    key = (projection["centre_id"], projection["attendance_date"])
                    if key in seen_recon_sangat_keys:
                        continue
                    seen_recon_sangat_keys.add(key)
                    yield values["id"], projection
                except AttendanceMappingError, MappingError, TypeError, ValueError:
                    continue

    source_digest, target_digest, source_count, target_count, actual_target_count = (
        _reconcile_projection(
            attendance_source_rows(),
            session,
            "sevadar_attendance",
            _ATTENDANCE_TABLE,
            _ATTENDANCE_COLUMNS,
            source_system,
            label="sevadar",
            batch_size=batch_size,
        )
    )
    (
        sangat_source_digest,
        sangat_target_digest,
        sangat_source_count,
        sangat_target_count,
        sangat_actual_target_count,
    ) = _reconcile_projection(
        sangat_source_rows(),
        session,
        "sangat_attendance",
        _SANGAT_TABLE,
        _SANGAT_COLUMNS,
        source_system,
        label="sangat",
        batch_size=batch_size,
    )
    return {
        "ok": (
            source_count == target_count == actual_target_count
            and sangat_source_count == sangat_target_count == sangat_actual_target_count
            and source_digest == target_digest
            and sangat_source_digest == sangat_target_digest
        ),
        "sevadar_source_rows": source_count,
        "sevadar_target_rows": actual_target_count,
        "sevadar_source_digest": source_digest,
        "sevadar_target_digest": target_digest,
        "sangat_source_rows": sangat_source_count,
        "sangat_target_rows": sangat_actual_target_count,
        "sangat_source_digest": sangat_source_digest,
        "sangat_target_digest": sangat_target_digest,
    }


def _projection_timestamp(
    decisions: tuple[Mapping[str, Any], ...],
    source_ref: SourceRef,
    field: str,
    value: Any,
    timezone: ZoneInfo,
) -> datetime | None:
    local = _parse_local(value)
    if local is None or local.tzinfo is not None:
        return local_timestamp_to_utc(local, timezone)
    try:
        return local_timestamp_to_utc(local, timezone)
    except AmbiguousWallTime:
        fold = _fold_from_decisions(decisions, source_ref, field, local, timezone)
        if fold is None:
            raise
        return local_timestamp_to_utc(local, timezone, fold=fold)
    except NonexistentWallTime:
        return local_timestamp_to_utc(local + timedelta(hours=1), timezone)


_ATTENDANCE_COLUMNS = (
    "id",
    "sevadar_id",
    "centre_id",
    "seva_area_id",
    "scheduled_time",
    "start_time",
    "business_day",
    "event_time",
    "event_end_time",
    "end_time",
    "source",
    "capture_method",
    "provenance_confidence",
    "recorded_at",
    "card_reference",
    "import_batch_id",
    "source_issuer",
    "logical_event_key",
    "manual_reason",
    "void_reason",
    "superseded_by_id",
    "corrects_attendance_id",
    "deleted_at",
    "created_by",
    "created_at",
    "updated_by",
    "updated_at",
)
_SANGAT_COLUMNS = (
    "id",
    "centre_id",
    "attendance_date",
    "cars",
    "adults_main_hall",
    "adults_family_area",
    "children_family_area",
    "children_story_time",
    "children_life_talk",
    "sangat_in_buses",
    "comments",
    "created_by",
    "created_at",
    "updated_by",
    "updated_at",
)


def _attendance_projection(
    values: Mapping[str, Any],
    seva: Mapping[str, Any],
    centre: Centre,
    area_id: str | None,
    source_system: str,
    decisions: tuple[Mapping[str, Any], ...] = (),
    timezone: ZoneInfo | None = None,
) -> dict[str, Any]:
    timezone = timezone or ZoneInfo(centre.timezone)
    ref = SourceRef.from_row(_ATTENDANCE_TABLE, values["id"], values)
    start = _projection_timestamp(decisions, ref, "start_time", values.get("start_time"), timezone)
    end = _projection_timestamp(decisions, ref, "end_time", values.get("end_time"), timezone)
    scheduled = _projection_timestamp(
        decisions, ref, "scheduled_time", values.get("scheduled_time"), timezone
    )
    manual_reason = None
    if start is not None and end is not None and end < start:
        end = start
        manual_reason = "attendance end time normalised to start time"
    return {
        "id": str(source_to_target_id(source_system, _ATTENDANCE_TABLE, values["id"])),
        "sevadar_id": str(
            source_to_target_id(source_system, "sevamgmt_sevadar", seva["sevadar_id"])
        ),
        "centre_id": str(
            source_to_target_id(source_system, "configmgmt_centre", seva["centre_id"])
        ),
        "seva_area_id": area_id,
        "scheduled_time": scheduled,
        "start_time": start,
        "business_day": start.astimezone(timezone).date() if start is not None else None,
        "event_time": start,
        "event_end_time": end,
        "end_time": end,
        "source": AttendanceSource.LEGACY,
        "capture_method": AttendanceCaptureMethod.IMPORT,
        "provenance_confidence": AttendanceProvenanceConfidence.UNKNOWN,
        "recorded_at": _audit_timestamp(values.get("updated_dttm")),
        "card_reference": None,
        "import_batch_id": f"{source_system}:attendance",
        "source_issuer": source_system,
        "logical_event_key": f"{source_system}:{_SEVA_TABLE}:{seva['id']}",
        "manual_reason": manual_reason,
        "void_reason": None,
        "superseded_by_id": None,
        "corrects_attendance_id": None,
        "deleted_at": None,
        "created_by": _audit_actor(source_system, values.get("created_by")),
        "created_at": _audit_timestamp(values.get("created_dttm")),
        "updated_by": _audit_actor(source_system, values.get("updated_by")),
        "updated_at": _audit_timestamp(values.get("updated_dttm")),
    }


def _sangat_projection(
    values: Mapping[str, Any], event: Mapping[str, Any], source_system: str
) -> dict[str, Any]:
    return {
        "id": str(source_to_target_id(source_system, _SANGAT_TABLE, values["id"])),
        "centre_id": str(
            source_to_target_id(source_system, "configmgmt_centre", event["centre_id"])
        ),
        "attendance_date": _sangat_date(values["event_date"]),
        "cars": _sangat_count(values["cars"], "cars"),
        "adults_main_hall": _sangat_count(values["adults_main_hall"], "adults_main_hall"),
        "adults_family_area": _sangat_count(values["adults_family_area"], "adults_family_area"),
        "children_family_area": _sangat_count(
            values["children_family_area"], "children_family_area"
        ),
        "children_story_time": _sangat_count(
            values["children_lwr_story_time"], "children_lwr_story_time"
        ),
        "children_life_talk": _sangat_count(values["children_life_talk"], "children_life_talk"),
        "sangat_in_buses": _sangat_count(values["sangat_in_buses"], "sangat_in_buses"),
        "comments": values.get("comments"),
        "created_by": _audit_actor(source_system, values.get("created_by")),
        "created_at": _audit_timestamp(values.get("created_dttm")),
        "updated_by": _audit_actor(source_system, values.get("updated_by")),
        "updated_at": _audit_timestamp(values.get("updated_dttm")),
    }


__all__ = [
    "AmbiguousWallTime",
    "NonexistentWallTime",
    "attendance_decision_issues",
    "local_timestamp_to_utc",
    "migrate_attendance",
    "reconcile_attendance",
]
