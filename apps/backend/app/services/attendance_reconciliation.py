"""Decision 022 import, matching, reconciliation and publication services."""

from __future__ import annotations

import csv
import hashlib
import io
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import and_, exists, or_, update
from sqlmodel import Session, col, select

from app.core.time import as_utc, centre_timezone, utc_now
from app.models.attendance import SevadarAttendance
from app.models.attendance_intake import (
    TemporaryAttendanceSubject,
    TemporaryCardAssignment,
    TemporaryCardStatus,
    TemporarySubjectAttendance,
    TemporarySubjectStatus,
)
from app.models.attendance_reconciliation import (
    MAX_IMPORT_BYTES,
    MAX_IMPORT_ROWS,
    AttendanceCsvImportForm,
    AttendanceImportBatch,
    AttendanceImportBatchCreate,
    AttendanceImportBatchStatus,
    AttendanceImportRow,
    AttendanceIntakeRecord,
    AttendanceMatchCandidate,
    AttendanceReconciliationDecision,
    AttendanceSubjectKind,
    AttendanceSubjectLink,
    IntakeRecordState,
    ReconciliationDecisionType,
    TemporaryCardOperation,
    TemporaryCardTransition,
    TemporaryCardTransitionCommand,
    TemporaryCardTransitionType,
)
from app.models.centre import Centre
from app.services import audit_service
from app.services.attendance_import_actions import link_upload_rows
from app.services.attendance_import_matcher import run_matching
from app.services.attendance_import_normalise import (
    normalise_email,
    normalise_phone,
    normalise_text,
    normalised_name,
    person_key,
)
from app.services.attendance_import_rows import update_batch_terminal_state
from app.services.audit_contract import AuditSource

TEMPORARY_ASSIGNMENT_TTL = timedelta(hours=24)
TEMPORARY_OPERATION_TTL = timedelta(hours=24)
INTAKE_RETENTION_PERIOD = timedelta(days=365)
TEMPORARY_TRANSITION_REPLAY_TTL = timedelta(minutes=5)
TEMPORARY_OPERATION_TOMBSTONE_TTL = timedelta(days=30)
PURGE_CHUNK_SIZE = 500
TERMINAL_INTAKE_STATES = (
    IntakeRecordState.INVALID,
    IntakeRecordState.PUBLISHED,
    IntakeRecordState.REJECTED,
    IntakeRecordState.NOT_A_MATCH,
    IntakeRecordState.SUPERSEDED,
    IntakeRecordState.WITHDRAWN,
)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, default=str, separators=(",", ":"))


def _hash(value: Any) -> str:
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


def _purged_digest(scope: str, value: str) -> str:
    message = f"{scope}:{value}".encode("utf-8")
    return hashlib.sha256(message).hexdigest()


def _event_value(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return as_utc(value).replace(tzinfo=None)


def _row_payload(row: AttendanceImportRow) -> dict[str, Any]:
    return row.model_dump(mode="json")


BLOCKING_WARNINGS = frozenset(
    {"missing_checkin_time", "invalid_checkin_time", "nonexistent_local_time"}
)
CSV_HEADER_MAP = {
    "id": "source_row_reference",
    "first name": "first_name",
    "last name": "last_name",
    "phone number": "mobile",
    "center location": "centre_location",
    "checkin time": "event_time",
    "checkout time": "event_end_time",
    "email address": "email",
    "vaccination status": "vaccination_status",
    "visitor status": "visitor_status",
    "company name": "company_name",
    "signed declaration": "signed_declaration",
    "corrected first name": "corrected_first_name",
    "corrected last name": "corrected_last_name",
    "corrected phone number": "corrected_mobile",
    "corrected email address": "corrected_email",
}
CSV_REQUIRED_FIELDS = frozenset(
    {
        "source_row_reference",
        "first_name",
        "last_name",
        "mobile",
        "event_time",
    }
)
CSV_DATETIME_FORMATS = ("%d/%m/%Y %H:%M", "%d/%m/%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S")
EVENT_KEY_LOOKUP_CHUNK = 500


@dataclass
class ParsedCsv:
    rows: list[AttendanceImportRow]
    duplicates_in_file: int


def _local_csv_datetime(value: datetime, timezone: ZoneInfo) -> tuple[datetime, bool]:
    """Return the UTC time and whether the local time has two readings.

    At the end of daylight saving the same local hour happens twice; the first
    reading (fold=0) wins. A time inside the skipped hour has no reading.
    """
    readings: dict[datetime, None] = {}
    for fold in (0, 1):
        utc_value = value.replace(tzinfo=timezone, fold=fold).astimezone(UTC)
        if utc_value.astimezone(timezone).replace(tzinfo=None) == value:
            readings.setdefault(utc_value)
    if not readings:
        raise ValueError("nonexistent")
    return next(iter(readings)), len(readings) > 1


def _read_csv_datetime(value: str) -> datetime | None:
    for date_format in CSV_DATETIME_FORMATS:
        try:
            return datetime.strptime(value, date_format)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _parse_csv_datetime(
    value: str, *, label: str, timezone: ZoneInfo | None
) -> tuple[datetime | None, list[str]]:
    if not value:
        return None, []
    parsed = _read_csv_datetime(value)
    if parsed is None:
        return None, [f"invalid_{label}_time"]
    if parsed.tzinfo is not None:
        return parsed.astimezone(UTC), []
    if timezone is None:
        return None, [f"invalid_{label}_time"]
    try:
        utc_value, ambiguous = _local_csv_datetime(parsed, timezone)
    except ValueError:
        code = "nonexistent_local_time" if label == "checkin" else "invalid_checkout_time"
        return None, [code]
    return utc_value, [f"ambiguous_dst_{label}"] if ambiguous else []


def _csv_name_warnings(values: dict[str, str]) -> list[str]:
    warnings = [f"missing_{field}" for field in ("first_name", "last_name") if not values[field]]
    if not values["mobile"]:
        warnings.append("missing_mobile")
    elif not normalise_phone(values["mobile"]):
        warnings.append("unreadable_mobile")
    return warnings


def _csv_row(
    raw_row: dict[str, str | None],
    by_key: dict[str, str],
    *,
    timezone: ZoneInfo | None,
) -> AttendanceImportRow:
    values = {field: (raw_row.get(header) or "").strip() for field, header in by_key.items()}
    values.update({field: "" for field in CSV_HEADER_MAP.values() if field not in values})
    warnings = _csv_name_warnings(values)
    event_time, checkin_warnings = _parse_csv_datetime(
        values["event_time"], label="checkin", timezone=timezone
    )
    event_end_time, checkout_warnings = _parse_csv_datetime(
        values["event_end_time"], label="checkout", timezone=timezone
    )
    warnings.extend(checkin_warnings)
    warnings.extend(checkout_warnings)
    if not values["event_time"]:
        warnings.append("missing_checkin_time")
    if event_time and event_end_time and event_end_time < event_time:
        event_end_time = None
        warnings.append("checkout_before_checkin")
    payload = {
        (key.strip() if key is not None else ""): (value or "").strip()
        for key, value in raw_row.items()
        if key is not None
    }
    source_id = values["source_row_reference"]
    if not source_id:
        source_id = _blank_source_id(values)
        warnings.append("missing_source_id")
    if event_time is None:
        event_key = f"{source_id}@unreadable-{_hash(payload)[:12]}"
    else:
        event_key = f"{source_id}@{event_time:%Y-%m-%dT%H:%MZ}"
    return AttendanceImportRow(
        source_row_reference=source_id,
        first_name=values["first_name"] or None,
        last_name=values["last_name"] or None,
        mobile=values["mobile"] or None,
        email=values["email"] or None,
        centre_location=values["centre_location"] or None,
        vaccination_status=values["vaccination_status"] or None,
        visitor_status=values["visitor_status"] or None,
        company_name=values["company_name"] or None,
        signed_declaration=values["signed_declaration"] or None,
        corrected_first_name=values["corrected_first_name"] or None,
        corrected_last_name=values["corrected_last_name"] or None,
        corrected_mobile=values["corrected_mobile"] or None,
        corrected_email=values["corrected_email"] or None,
        event_time=event_time,
        event_end_time=event_end_time,
        logical_event_key=event_key,
        parser_warnings=warnings,
        payload=payload,
    )


def _blank_source_id(values: dict[str, str]) -> str:
    """Stand-in ID for a row without one, so the same person re-uploaded keys the same."""
    basis = "|".join(
        (
            normalise_text(values["first_name"]),
            normalise_text(values["last_name"]),
            normalise_phone(values["mobile"]),
        )
    )
    return f"blank-{hashlib.sha256(basis.encode('utf-8')).hexdigest()[:12]}"


def _row_signature(row: AttendanceImportRow) -> tuple[str, ...]:
    mobile = normalise_phone(row.mobile) or normalise_text(row.mobile)
    end = f"{row.event_end_time:%Y-%m-%dT%H:%MZ}" if row.event_end_time else ""
    return (
        normalised_name(row.first_name, row.last_name),
        mobile,
        normalise_email(row.email),
        end,
        normalise_text(row.visitor_status),
        normalise_text(row.company_name),
        normalised_name(row.corrected_first_name, row.corrected_last_name),
        normalise_phone(row.corrected_mobile),
        normalise_email(row.corrected_email),
    )


def _collapse_duplicates(candidates: list[AttendanceImportRow]) -> ParsedCsv:
    kept: dict[str, AttendanceImportRow] = {}
    seen: dict[str, set[tuple[str, ...]]] = {}
    duplicates = 0
    for row in candidates:
        key = row.logical_event_key or ""
        signature = _row_signature(row)
        first = kept.get(key)
        if first is None:
            kept[key] = row
            seen[key] = {signature}
            continue
        duplicates += 1
        if signature in seen[key]:
            continue
        seen[key].add(signature)
        first.payload.setdefault("variants", []).append(row.payload)
        if "conflicting_duplicate_in_file" not in first.parser_warnings:
            first.parser_warnings.append("conflicting_duplicate_in_file")
    return ParsedCsv(rows=list(kept.values()), duplicates_in_file=duplicates)


def parse_attendance_csv(raw_csv: bytes, *, timezone: ZoneInfo | None = None) -> ParsedCsv:
    """Parse supplied attendance export columns without changing source values."""
    try:
        text_value = raw_csv.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("CSV must use UTF-8 encoding") from exc
    if not text_value.strip():
        raise ValueError("CSV is empty")
    first_line = text_value.splitlines()[0]
    delimiter = "\t" if "\t" in first_line and "," not in first_line else ","
    reader = csv.DictReader(io.StringIO(text_value), delimiter=delimiter)
    by_key: dict[str, str] = {}
    for header in reader.fieldnames or []:
        key = header.strip().casefold()
        if key in CSV_HEADER_MAP:
            field = CSV_HEADER_MAP[key]
            if field in by_key:
                raise ValueError(f"CSV contains duplicate header: {header}")
            by_key[field] = header
    missing = sorted(CSV_REQUIRED_FIELDS - set(by_key))
    if missing:
        expected = ", ".join(CSV_HEADER_MAP)
        raise ValueError(f"CSV headers missing: {', '.join(missing)}. Expected: {expected}")

    candidates: list[AttendanceImportRow] = []
    for row_number, raw_row in enumerate(reader, start=2):
        if row_number > MAX_IMPORT_ROWS + 1:
            raise ValueError(f"CSV contains more than {MAX_IMPORT_ROWS} rows")
        if None in raw_row:
            raise ValueError(f"CSV contains extra fields on row {row_number}")
        candidates.append(_csv_row(raw_row, by_key, timezone=timezone))
    if not candidates:
        raise ValueError("CSV contains no attendance rows")
    return _collapse_duplicates(candidates)


def _batch_hash(body: AttendanceImportBatchCreate) -> str:
    return _hash(
        {
            "source_system": body.source_system,
            "source_issuer": body.source_issuer,
            "source_revision": body.source_revision,
            "centre_id": body.centre_id,
            "intent": body.intent,
            "rows": [_row_payload(row) for row in body.rows],
        }
    )


def _batch_by_file_hash(
    db: Session, *, centre_id: str, source_file_hash: str
) -> AttendanceImportBatch | None:
    return db.exec(
        select(AttendanceImportBatch).where(
            AttendanceImportBatch.centre_id == centre_id,
            AttendanceImportBatch.source_file_hash == source_file_hash,
        )
    ).first()


def _existing_batch(
    db: Session, body: AttendanceImportBatchCreate, source_hash: str
) -> AttendanceImportBatch | None:
    repeat = _batch_by_file_hash(db, centre_id=body.centre_id, source_file_hash=source_hash)
    if repeat is not None:
        return repeat
    same_revision = db.exec(
        select(AttendanceImportBatch).where(
            AttendanceImportBatch.centre_id == body.centre_id,
            AttendanceImportBatch.source_issuer == body.source_issuer,
            AttendanceImportBatch.source_revision == body.source_revision,
        )
    ).first()
    if same_revision is not None:
        raise HTTPException(
            status_code=409,
            detail=(
                "This upload could not be saved: another file was already uploaded with the "
                "same name and time. Upload the file again."
            ),
        )
    return None


def _queued_event_keys(db: Session, *, centre_id: str, issuer: str, keys: list[str]) -> set[str]:
    found: set[str] = set()
    for start in range(0, len(keys), EVENT_KEY_LOOKUP_CHUNK):
        chunk = keys[start : start + EVENT_KEY_LOOKUP_CHUNK]
        found.update(
            db.exec(
                select(AttendanceIntakeRecord.logical_event_key).where(
                    AttendanceIntakeRecord.centre_id == centre_id,
                    AttendanceIntakeRecord.source_issuer == issuer,
                    col(AttendanceIntakeRecord.logical_event_key).in_(chunk),
                    col(AttendanceIntakeRecord.state).not_in(
                        [IntakeRecordState.SUPERSEDED, IntakeRecordState.WITHDRAWN]
                    ),
                )
            ).all()
        )
    return found


def _row_warnings(
    row: AttendanceImportRow, centre: Centre, *, is_csv: bool
) -> tuple[list[str], datetime | None, datetime | None]:
    warnings = list(row.parser_warnings)
    event_time = _event_value(row.event_time)
    event_end = _event_value(row.event_end_time)
    if event_time is None and not BLOCKING_WARNINGS.intersection(warnings):
        warnings.append("missing_checkin_time")
    if event_time and event_end and event_end < event_time:
        event_end = None
        warnings.append("checkout_before_checkin")
    if is_csv and row.centre_location:
        centre_values = {normalise_text(centre.name), normalise_text(centre.code)}
        if normalise_text(row.centre_location) not in centre_values:
            warnings.append("centre_location_mismatch")
    return warnings, event_time, event_end


def _new_intake_record(
    *,
    batch: AttendanceImportBatch,
    body: AttendanceImportBatchCreate,
    row: AttendanceImportRow,
    event_key: str,
    warnings: list[str],
    event_time: datetime | None,
    event_end: datetime | None,
    actor_id: str,
) -> AttendanceIntakeRecord:
    payload = _row_payload(row)
    record = AttendanceIntakeRecord(
        batch_id=batch.id,
        centre_id=body.centre_id,
        source_row_reference=row.source_row_reference,
        source_revision=body.source_revision,
        source_issuer=body.source_issuer,
        raw_first_name=row.first_name,
        raw_last_name=row.last_name,
        raw_mobile=row.mobile,
        raw_email=row.email,
        raw_centre_location=row.centre_location,
        raw_vaccination_status=row.vaccination_status,
        raw_visitor_status=row.visitor_status,
        raw_company_name=row.company_name,
        raw_signed_declaration=row.signed_declaration,
        corrected_first_name=row.corrected_first_name,
        corrected_last_name=row.corrected_last_name,
        corrected_mobile=row.corrected_mobile,
        corrected_email=row.corrected_email,
        normalised_name=normalised_name(row.first_name, row.last_name) or None,
        normalised_mobile=normalise_phone(row.mobile) or None,
        normalised_email=normalise_email(row.email) or None,
        corrected_normalised_name=normalised_name(row.corrected_first_name, row.corrected_last_name)
        or None,
        corrected_normalised_mobile=normalise_phone(row.corrected_mobile) or None,
        corrected_normalised_email=normalise_email(row.corrected_email) or None,
        raw_payload_json=_json(payload),
        content_hash=_hash(payload),
        validation_warnings_json=_json(warnings),
        event_time=event_time,
        event_end_time=event_end,
        logical_event_key=event_key,
        state=IntakeRecordState.RECEIVED,
        purge_after=utc_now() + timedelta(days=30 if event_time is None else 365),
        created_by=actor_id,
        updated_by=actor_id,
    )
    record.person_key = person_key(
        record_id=record.id,
        first=row.first_name,
        last=row.last_name,
        mobile=row.mobile,
        email=row.email,
        corrected_first=row.corrected_first_name,
        corrected_last=row.corrected_last_name,
        corrected_mobile=row.corrected_mobile,
        corrected_email=row.corrected_email,
    )
    return record


def _import_manifest(
    source_hash: str, filename: str | None, *, is_csv: bool, summary: dict[str, int]
) -> str:
    return _json(
        {
            "rows": summary["rows_in_file"],
            "hash": source_hash,
            "filename": filename,
            "format": "csv" if is_csv else "structured",
            "summary": summary,
        }
    )


def _start_batch(
    db: Session,
    *,
    body: AttendanceImportBatchCreate,
    actor_id: str,
    source_hash: str,
    source_filename: str | None,
    is_csv: bool,
    summary: dict[str, int],
) -> AttendanceImportBatch:
    batch = AttendanceImportBatch(
        source_system=body.source_system,
        source_issuer=body.source_issuer,
        source_file_hash=source_hash,
        source_revision=body.source_revision,
        centre_id=body.centre_id,
        intent=body.intent,
        status=AttendanceImportBatchStatus.RECEIVED,
        row_count=0,
        manifest_json=_import_manifest(
            source_hash, source_filename, is_csv=is_csv, summary=summary
        ),
        actor_user_id=actor_id,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(batch)
    db.flush()
    return batch


def _store_row(
    db: Session,
    *,
    batch: AttendanceImportBatch,
    body: AttendanceImportBatchCreate,
    centre: Centre,
    row: AttendanceImportRow,
    event_key: str,
    actor_id: str,
    is_csv: bool,
) -> AttendanceIntakeRecord:
    """Store one row: INVALID when a blocking warning makes it unreadable, else RECEIVED."""
    warnings, event_time, event_end = _row_warnings(row, centre, is_csv=is_csv)
    record = _new_intake_record(
        batch=batch,
        body=body,
        row=row,
        event_key=event_key,
        warnings=warnings,
        event_time=event_time,
        event_end=event_end,
        actor_id=actor_id,
    )
    if BLOCKING_WARNINGS.intersection(warnings):
        record.state = IntakeRecordState.INVALID
    db.add(record)
    db.flush()
    return record


def _store_rows(
    db: Session,
    *,
    batch: AttendanceImportBatch,
    body: AttendanceImportBatchCreate,
    centre: Centre,
    actor_id: str,
    is_csv: bool,
    summary: dict[str, int],
) -> list[str]:
    """Store the new rows of the batch; return the IDs of the readable ones."""
    event_keys = [
        row.logical_event_key
        or f"{body.source_issuer}:{body.source_revision}:{row.source_row_reference}"
        for row in body.rows
    ]
    queued = _queued_event_keys(
        db, centre_id=body.centre_id, issuer=body.source_issuer, keys=event_keys
    )
    seen_keys: set[str] = set()
    readable: list[str] = []
    for row, event_key in zip(body.rows, event_keys, strict=True):
        if event_key in queued:
            summary["already_in_queue"] += 1
        elif event_key in seen_keys:
            summary["duplicates_in_file"] += 1
        else:
            seen_keys.add(event_key)
            record = _store_row(
                db,
                batch=batch,
                body=body,
                centre=centre,
                row=row,
                event_key=event_key,
                actor_id=actor_id,
                is_csv=is_csv,
            )
            if record.state == IntakeRecordState.INVALID:
                summary["unreadable"] += 1
            else:
                summary["added"] += 1
                readable.append(record.id)
    return readable


def _finish_batch(
    db: Session,
    batch: AttendanceImportBatch,
    *,
    source_filename: str | None,
    is_csv: bool,
    summary: dict[str, int],
    actor_id: str,
) -> None:
    valid = summary["added"] + summary["already_in_sims"]
    stored = valid + summary["unreadable"]
    now = utc_now()
    batch.row_count = stored
    batch.valid_count = valid
    batch.invalid_count = summary["unreadable"]
    batch.manifest_json = _import_manifest(
        batch.source_file_hash, source_filename, is_csv=is_csv, summary=summary
    )
    if stored == 0:
        batch.status = AttendanceImportBatchStatus.CLOSED
        batch.closed_at = now
    elif summary["unreadable"] == stored:
        batch.status = AttendanceImportBatchStatus.INVALID
    else:
        batch.status = AttendanceImportBatchStatus.READY
    batch.validated_at = now
    audit_service.record_audit(
        db,
        entity_type="attendance_import_batch",
        entity_id=batch.id,
        action="attendance.import.receive",
        actor_id=actor_id,
        centre_id=batch.centre_id,
        field="status",
        old_value=None,
        new_value={"rows": stored, "valid": valid, "invalid": summary["unreadable"]},
    )


def _score_and_link(
    db: Session, *, centre_id: str, readable: list[str], actor_id: str, summary: dict[str, int]
) -> None:
    """Score the new rows, then link those already in SIMS (spec 6.5); creates no attendance."""
    # After every row is stored, so rows of one typed person are scored once.
    run_matching(db, centre_id=centre_id, record_ids=readable, actor_id=actor_id)
    linked = link_upload_rows(db, centre_id=centre_id, record_ids=readable, actor_id=actor_id)
    summary["already_in_sims"] = linked
    summary["added"] -= linked


def create_import_batch(
    db: Session,
    *,
    body: AttendanceImportBatchCreate,
    actor_id: str,
    source_file_hash: str | None = None,
    source_filename: str | None = None,
    duplicates_in_file: int = 0,
) -> AttendanceImportBatch:
    centre = db.get(Centre, body.centre_id)
    if centre is None:
        raise HTTPException(status_code=422, detail="centre_id not found")
    source_hash = source_file_hash or _batch_hash(body)
    existing = _existing_batch(db, body, source_hash)
    if existing is not None:
        return existing
    is_csv = source_file_hash is not None
    summary = {
        "rows_in_file": len(body.rows) + duplicates_in_file,
        "added": 0,
        "already_in_sims": 0,
        "already_in_queue": 0,
        "duplicates_in_file": duplicates_in_file,
        "unreadable": 0,
    }
    batch = _start_batch(
        db,
        body=body,
        actor_id=actor_id,
        source_hash=source_hash,
        source_filename=source_filename,
        is_csv=is_csv,
        summary=summary,
    )
    readable = _store_rows(
        db,
        batch=batch,
        body=body,
        centre=centre,
        actor_id=actor_id,
        is_csv=is_csv,
        summary=summary,
    )
    _score_and_link(
        db, centre_id=body.centre_id, readable=readable, actor_id=actor_id, summary=summary
    )
    _finish_batch(
        db,
        batch,
        source_filename=source_filename,
        is_csv=is_csv,
        summary=summary,
        actor_id=actor_id,
    )
    if summary["already_in_sims"]:
        update_batch_terminal_state(db, batch.id, now=utc_now())
    db.commit()
    db.refresh(batch)
    return batch


def _default_source_revision(filename: str | None, source_hash: str) -> str:
    stamp = f"{utc_now():%Y-%m-%d %H:%M:%S}Z"
    return f"{(filename or 'upload')[:90]} {stamp} {source_hash[:8]}"


def create_csv_import_batch(
    db: Session,
    *,
    form: AttendanceCsvImportForm,
    raw_csv: bytes,
    filename: str | None,
    actor_id: str,
) -> AttendanceImportBatch:
    if len(raw_csv) > MAX_IMPORT_BYTES:
        raise HTTPException(status_code=413, detail="CSV exceeds the 25 MiB limit")
    if db.get(Centre, form.centre_id) is None:
        raise HTTPException(status_code=422, detail="centre_id not found")
    file_hash = hashlib.sha256(raw_csv).hexdigest()
    repeat = _batch_by_file_hash(db, centre_id=form.centre_id, source_file_hash=file_hash)
    if repeat is not None:
        return repeat
    try:
        parsed = parse_attendance_csv(raw_csv, timezone=centre_timezone(db, form.centre_id))
        body = AttendanceImportBatchCreate(
            **form.model_dump(exclude={"source_revision"}),
            source_revision=form.source_revision or _default_source_revision(filename, file_hash),
            rows=parsed.rows,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return create_import_batch(
        db,
        body=body,
        actor_id=actor_id,
        source_file_hash=file_hash,
        source_filename=filename,
        duplicates_in_file=parsed.duplicates_in_file,
    )


def transition_temporary_card(
    db: Session,
    *,
    assignment_id: str,
    body: TemporaryCardTransitionCommand,
    actor_id: str,
) -> dict[str, Any]:
    assignment = db.get(TemporaryCardAssignment, assignment_id)
    if assignment is None:
        raise HTTPException(status_code=404, detail="Temporary card assignment not found")
    if assignment.centre_id != body.centre_id:
        raise HTTPException(status_code=403, detail="Centre mismatch")
    key_digest = _hash(body.idempotency_key)
    payload_hash = _hash(body.model_dump(mode="json"))
    previous = db.exec(
        select(TemporaryCardTransition).where(
            TemporaryCardTransition.assignment_id == assignment_id,
            TemporaryCardTransition.operation_key_digest == key_digest,
        )
    ).first()
    if previous is not None:
        if previous.payload_hash != payload_hash:
            raise HTTPException(
                status_code=409, detail="Card transition idempotency payload changed"
            )
        if as_utc(previous.created_at) + TEMPORARY_TRANSITION_REPLAY_TTL <= utc_now():
            raise HTTPException(status_code=409, detail="Card transition idempotency key expired")
        return json.loads(previous.result_json)
    if assignment.status != TemporaryCardStatus.ASSIGNED.value:
        raise HTTPException(status_code=409, detail="Temporary card assignment is terminal")
    now = utc_now()
    if assignment.expires_at is not None and assignment.expires_at <= now:
        changed = db.execute(
            update(TemporaryCardAssignment)
            .where(
                TemporaryCardAssignment.id == assignment.id,
                TemporaryCardAssignment.status == TemporaryCardStatus.ASSIGNED.value,
                TemporaryCardAssignment.revision == assignment.revision,
                TemporaryCardAssignment.expires_at <= now,
            )
            .values(
                status=TemporaryCardStatus.EXPIRED.value,
                assigned_to=now,
                revision=TemporaryCardAssignment.revision + 1,
                updated_by=actor_id,
            )
        ).rowcount
        if changed != 1:
            db.rollback()
            raise HTTPException(
                status_code=409,
                detail="Temporary card assignment changed; refresh",
            )
        subject = db.get(TemporaryAttendanceSubject, assignment.temporary_subject_id)
        if subject is not None:
            subject.review_due_at = min(
                as_utc(subject.collected_at) + timedelta(days=730),
                now + timedelta(days=365),
            )
            db.add(subject)
        db.commit()
        raise HTTPException(status_code=409, detail="Temporary card assignment has expired")
    target_status = {
        TemporaryCardTransitionType.RETURN: TemporaryCardStatus.RETURNED.value,
        TemporaryCardTransitionType.REVOKE: TemporaryCardStatus.REVOKED.value,
        TemporaryCardTransitionType.EXPIRE: TemporaryCardStatus.EXPIRED.value,
    }[body.transition]
    changed = db.execute(
        update(TemporaryCardAssignment)
        .where(
            TemporaryCardAssignment.id == assignment.id,
            TemporaryCardAssignment.status == TemporaryCardStatus.ASSIGNED.value,
            TemporaryCardAssignment.revision == assignment.revision,
            or_(
                TemporaryCardAssignment.expires_at.is_(None),
                TemporaryCardAssignment.expires_at > now,
            ),
        )
        .values(
            status=target_status,
            assigned_to=now,
            revision=TemporaryCardAssignment.revision + 1,
            updated_by=actor_id,
        )
    ).rowcount
    if changed != 1:
        db.rollback()
        replay = db.exec(
            select(TemporaryCardTransition).where(
                TemporaryCardTransition.assignment_id == assignment_id,
                TemporaryCardTransition.operation_key_digest == key_digest,
            )
        ).first()
        if replay is not None:
            if replay.payload_hash != payload_hash:
                raise HTTPException(
                    status_code=409, detail="Card transition idempotency payload changed"
                )
            if as_utc(replay.created_at) + TEMPORARY_TRANSITION_REPLAY_TTL <= utc_now():
                raise HTTPException(
                    status_code=409, detail="Card transition idempotency key expired"
                )
            return json.loads(replay.result_json)
        raise HTTPException(status_code=409, detail="Temporary card assignment changed; refresh")
    subject = db.get(TemporaryAttendanceSubject, assignment.temporary_subject_id)
    if subject is not None:
        subject.review_due_at = min(
            as_utc(subject.collected_at) + timedelta(days=730),
            now + timedelta(days=365),
        )
        db.add(subject)
    result = {"assignment_id": assignment.id, "status": target_status, "replayed": False}
    db.add(
        TemporaryCardTransition(
            assignment_id=assignment.id,
            transition=body.transition,
            from_status=TemporaryCardStatus.ASSIGNED.value,
            to_status=target_status,
            operation_key_digest=key_digest,
            payload_hash=payload_hash,
            actor_user_id=actor_id,
            result_json=_json(result),
            created_by=actor_id,
            updated_by=actor_id,
        )
    )
    audit_service.record_audit(
        db,
        entity_type="temporary_card_assignment",
        entity_id=assignment.id,
        action="temp.card.transition",
        actor_id=actor_id,
        centre_id=assignment.centre_id,
        field="status",
        old_value=TemporaryCardStatus.ASSIGNED.value,
        new_value=target_status,
    )
    db.commit()
    return result


def purge_expired_intake_data(db: Session, *, now: datetime | None = None) -> int:
    cutoff = now or utc_now()
    retention_deadline = cutoff - INTAKE_RETENTION_PERIOD
    absolute_deadline = cutoff - (INTAKE_RETENTION_PERIOD * 2)
    purged = 0
    expired_operations = db.exec(
        select(TemporaryCardOperation)
        .where(TemporaryCardOperation.expires_at <= cutoff)
        .limit(PURGE_CHUNK_SIZE)
    ).all()
    for operation in expired_operations:
        if operation.expires_at + TEMPORARY_OPERATION_TOMBSTONE_TTL <= cutoff:
            db.delete(operation)
        else:
            operation.result_json = _json({"expired": True})
            db.add(operation)
    temporary_subject_ids: set[str] = set()
    terminal_states = [
        IntakeRecordState.INVALID,
        IntakeRecordState.PUBLISHED,
        IntakeRecordState.REJECTED,
        IntakeRecordState.NOT_A_MATCH,
        IntakeRecordState.SUPERSEDED,
        IntakeRecordState.WITHDRAWN,
    ]
    batches = db.exec(
        select(AttendanceImportBatch).where(
            AttendanceImportBatch.status.in_(
                [
                    AttendanceImportBatchStatus.INVALID,
                    AttendanceImportBatchStatus.READY,
                    AttendanceImportBatchStatus.PUBLISHED,
                ]
            ),
            AttendanceImportBatch.closed_at.is_(None),
        )
    ).all()
    for batch in batches:
        open_record = db.exec(
            select(AttendanceIntakeRecord.id).where(
                AttendanceIntakeRecord.batch_id == batch.id,
                AttendanceIntakeRecord.state.notin_(terminal_states),
            )
        ).first()
        if open_record is not None and batch.submitted_at <= retention_deadline:
            stale_records = db.exec(
                select(AttendanceIntakeRecord)
                .where(
                    AttendanceIntakeRecord.batch_id == batch.id,
                    AttendanceIntakeRecord.state.notin_(terminal_states),
                )
                .with_for_update()
            ).all()
            for record in stale_records:
                previous_state = record.state
                warnings = json.loads(record.validation_warnings_json)
                if "retention_expired" not in warnings:
                    warnings.append("retention_expired")
                expected_version = record.row_version
                retention_decision = AttendanceReconciliationDecision(
                    intake_record_id=record.id,
                    decision=ReconciliationDecisionType.REJECTED,
                    expected_row_version=expected_version,
                    row_version_after=expected_version + 1,
                    decision_key=_purged_digest("retention-decision", record.id),
                    payload_hash=_hash({"decision": "REJECTED", "reason": "retention_expired"}),
                    reason="Retention deadline expired",
                    previous_decision_id=record.current_decision_id,
                    evidence_snapshot_json=_json({"system": "retention"}),
                    actor_user_id=batch.actor_user_id,
                    created_by=batch.actor_user_id,
                    updated_by=batch.actor_user_id,
                )
                db.add(retention_decision)
                db.flush()
                record.state = IntakeRecordState.REJECTED
                record.row_version = expected_version + 1
                record.current_decision_id = retention_decision.id
                record.validation_warnings_json = _json(warnings)
                db.add(record)
                audit_service.record_registered(
                    db,
                    entity_type="attendance_intake_record",
                    entity_id=record.id,
                    action="attendance.import.retention_reject",
                    actor_id="system",
                    centre_id=record.centre_id,
                    field="state",
                    old_value=previous_state.value,
                    new_value="REJECTED",
                    source=AuditSource.SYSTEM,
                )
            batch.status = AttendanceImportBatchStatus.CLOSED
            batch.closed_at = cutoff
            db.add(batch)
            continue
        if open_record is None:
            batch.status = AttendanceImportBatchStatus.CLOSED
            batch.closed_at = batch.published_at or batch.submitted_at
            db.add(batch)
    db.flush()
    records = db.exec(
        select(AttendanceIntakeRecord)
        .join(AttendanceImportBatch, AttendanceImportBatch.id == AttendanceIntakeRecord.batch_id)
        .where(
            AttendanceImportBatch.status.in_(
                [AttendanceImportBatchStatus.CLOSED, AttendanceImportBatchStatus.PUBLISHED]
            ),
            AttendanceImportBatch.closed_at.is_not(None),
            or_(
                AttendanceImportBatch.closed_at <= retention_deadline,
                AttendanceIntakeRecord.event_time <= absolute_deadline,
                and_(
                    AttendanceIntakeRecord.event_time.is_(None),
                    AttendanceIntakeRecord.purge_after <= cutoff,
                ),
            ),
            AttendanceIntakeRecord.state.in_(terminal_states),
            AttendanceIntakeRecord.purged_at.is_(None),
        )
        .with_for_update()
        .limit(PURGE_CHUNK_SIZE)
    ).all()
    for record in records:
        if record.state not in terminal_states:
            continue
        decisions = db.exec(
            select(AttendanceReconciliationDecision).where(
                AttendanceReconciliationDecision.intake_record_id == record.id
            )
        ).all()
        for decision in decisions:
            if (
                decision.target_kind is AttendanceSubjectKind.TEMPORARY
                and decision.target_id is not None
            ):
                temporary_subject_ids.add(decision.target_id)
            decision.evidence_snapshot_json = _json({"purged": True})
            decision.reason = "purged"
            db.add(decision)
        candidates = db.exec(
            select(AttendanceMatchCandidate).where(
                AttendanceMatchCandidate.intake_record_id == record.id
            )
        ).all()
        for candidate in candidates:
            candidate.signals_json = _json({"purged": True})
            db.add(candidate)
        links = db.exec(
            select(AttendanceSubjectLink).where(AttendanceSubjectLink.intake_record_id == record.id)
        ).all()
        for link in links:
            if link.subject_kind is AttendanceSubjectKind.PERMANENT:
                attendance = db.get(SevadarAttendance, link.attendance_id)
            else:
                attendance = db.get(TemporarySubjectAttendance, link.attendance_id)
            if attendance is not None:
                attendance.source_issuer = _purged_digest(
                    "attendance-source-issuer", attendance.source_issuer or ""
                )
                attendance.logical_event_key = _purged_digest(
                    "attendance-logical-event", attendance.logical_event_key or ""
                )
                if isinstance(attendance, TemporarySubjectAttendance):
                    attendance.source_row_reference = _purged_digest(
                        "attendance-source-row", attendance.source_row_reference or ""
                    )
                db.add(attendance)
            link.source_issuer = _purged_digest("attendance-source-issuer", link.source_issuer)
            link.logical_event_key = _purged_digest(
                "attendance-logical-event", link.logical_event_key
            )
            db.add(link)
        record.raw_first_name = None
        record.raw_last_name = None
        record.raw_mobile = None
        record.raw_email = None
        record.raw_centre_location = None
        record.raw_vaccination_status = None
        record.raw_visitor_status = None
        record.raw_company_name = None
        record.raw_signed_declaration = None
        record.normalised_name = None
        record.normalised_mobile = None
        record.normalised_email = None
        record.raw_payload_json = _json({"purged": True})
        record.content_hash = _purged_digest("attendance-record", record.id)
        record.source_row_reference = _purged_digest(
            "attendance-source-row", record.source_row_reference
        )
        record.source_revision = _purged_digest(
            "attendance-source-revision", record.source_revision
        )
        record.logical_event_key = _purged_digest(
            "attendance-logical-event", record.logical_event_key
        )
        record.validation_warnings_json = _json(["raw_values_purged"])
        record.purged_at = cutoff
        db.add(record)
        batch = db.get(AttendanceImportBatch, record.batch_id)
        if batch is None:
            continue
        audit_service.record_registered(
            db,
            entity_type="attendance_intake_record",
            entity_id=record.id,
            action="attendance.import.purge",
            actor_id="system",
            centre_id=record.centre_id,
            field="purged_at",
            old_value=None,
            new_value=cutoff.isoformat(),
            source=AuditSource.SYSTEM,
        )
        purged += 1
    purged_batches = db.exec(
        select(AttendanceImportBatch)
        .join(AttendanceIntakeRecord, AttendanceIntakeRecord.batch_id == AttendanceImportBatch.id)
        .where(AttendanceIntakeRecord.purged_at.is_not(None))
        .where(
            ~exists(
                select(AttendanceIntakeRecord.id)
                .where(
                    AttendanceIntakeRecord.batch_id == AttendanceImportBatch.id,
                    AttendanceIntakeRecord.purged_at.is_(None),
                )
                .correlate(AttendanceImportBatch)
            )
        )
        .distinct()
        .limit(PURGE_CHUNK_SIZE)
    ).all()
    for batch in purged_batches:
        manifest = json.loads(batch.manifest_json)
        manifest["filename"] = None
        redacted_manifest_hash = _purged_digest("attendance-manifest", batch.id)
        for key in ("hash", "source_file_hash", "content_hash"):
            if key in manifest:
                manifest[key] = redacted_manifest_hash
        batch.manifest_json = _json(manifest)
        batch.source_file_hash = redacted_manifest_hash
        db.add(batch)
    db.flush()
    temporary_subject_ids.update(
        db.exec(
            select(TemporaryAttendanceSubject.id).where(
                TemporaryAttendanceSubject.review_due_at <= cutoff,
                TemporaryAttendanceSubject.purged_at.is_(None),
            )
        ).all()
    )
    for subject_id in temporary_subject_ids:
        subject = db.exec(
            select(TemporaryAttendanceSubject)
            .where(TemporaryAttendanceSubject.id == subject_id)
            .with_for_update()
        ).first()
        if subject is None:
            continue
        if subject.review_due_at is None or subject.review_due_at > cutoff:
            continue
        retained_record = db.exec(
            select(AttendanceIntakeRecord.id)
            .join(
                AttendanceReconciliationDecision,
                AttendanceReconciliationDecision.intake_record_id == AttendanceIntakeRecord.id,
            )
            .where(
                AttendanceReconciliationDecision.target_kind == AttendanceSubjectKind.TEMPORARY,
                AttendanceReconciliationDecision.target_id == subject_id,
                AttendanceIntakeRecord.purged_at.is_(None),
                AttendanceIntakeRecord.state.notin_(TERMINAL_INTAKE_STATES),
            )
            .limit(1)
        ).first()
        active_assignment = db.exec(
            select(TemporaryCardAssignment.id)
            .where(
                TemporaryCardAssignment.temporary_subject_id == subject_id,
                TemporaryCardAssignment.status == TemporaryCardStatus.ASSIGNED.value,
                or_(
                    TemporaryCardAssignment.expires_at.is_(None),
                    TemporaryCardAssignment.expires_at > cutoff,
                ),
            )
            .limit(1)
        ).first()
        if retained_record is not None or active_assignment is not None:
            continue
        subject.first_name = None
        subject.last_name = None
        subject.mobile = None
        subject.email = None
        subject.notes = None
        subject.source_reference = None
        subject.status = TemporarySubjectStatus.ENDED.value
        subject.purged_at = cutoff
        subject.revision += 1
        db.add(subject)
        audit_service.record_registered(
            db,
            entity_type="temporary_attendance_subject",
            entity_id=subject.id,
            action="temp.subject.purge",
            actor_id="system",
            centre_id=subject.centre_id,
            field="purged_at",
            old_value=None,
            new_value=cutoff.isoformat(),
            source=AuditSource.SYSTEM,
        )
    db.commit()
    return purged
