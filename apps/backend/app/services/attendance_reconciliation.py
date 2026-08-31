"""Decision 022 import, matching, reconciliation and publication services."""

from __future__ import annotations

import csv
import difflib
import hashlib
import hmac
import io
import json
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import and_, exists, or_, text, update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.core.config import settings
from app.core.time import as_utc, centre_timezone, utc_now
from app.models.attendance import (
    AttendanceCaptureMethod,
    AttendanceProvenanceConfidence,
    AttendanceSource,
    SevadarAttendance,
)
from app.models.attendance_intake import (
    TemporaryAttendanceSubject,
    TemporaryCardAssignment,
    TemporaryCardStatus,
    TemporarySubjectAttendance,
    TemporarySubjectStatus,
)
from app.models.attendance_reconciliation import (
    BULK_PREVIEW_TTL,
    MAX_BULK_CHUNK_ROWS,
    MAX_BULK_ROWS,
    MAX_IMPORT_BYTES,
    MAX_IMPORT_ROWS,
    AttendanceBulkApplyCommand,
    AttendanceBulkChunk,
    AttendanceBulkChunkStatus,
    AttendanceBulkOperation,
    AttendanceBulkOperationStatus,
    AttendanceBulkPreviewCommand,
    AttendanceCsvImportForm,
    AttendanceDecisionCommand,
    AttendanceImportBatch,
    AttendanceImportBatchCreate,
    AttendanceImportBatchStatus,
    AttendanceImportRow,
    AttendanceIntakeRecord,
    AttendanceMatchCandidate,
    AttendanceReconciliationDecision,
    AttendanceSubjectKind,
    AttendanceSubjectLink,
    CandidateState,
    IntakeRecordState,
    ReconciliationDecisionType,
    TemporaryCardOperation,
    TemporaryCardTransition,
    TemporaryCardTransitionCommand,
    TemporaryCardTransitionType,
)
from app.models.centre import Centre
from app.services import audit_service
from app.services.audit_contract import AuditSource

MATCH_ALGORITHM_VERSION = "plan07-candidates-v1"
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
    return hmac.new(settings.SECRET_KEY.encode("utf-8"), message, hashlib.sha256).hexdigest()


def _normalise_text(value: str | None) -> str:
    return " ".join((value or "").casefold().split())


def _normalise_phone(value: str | None) -> str:
    return "".join(char for char in (value or "") if char.isdigit())


def _normalise_email(value: str | None) -> str:
    return _normalise_text(value)


def _normalised_name(first_name: str | None, last_name: str | None) -> str:
    return _normalise_text(f"{first_name or ''} {last_name or ''}")


def _event_value(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return as_utc(value).replace(tzinfo=None)


def _local_csv_datetime(value: datetime, timezone: ZoneInfo) -> datetime:
    candidates: dict[datetime, datetime] = {}
    for fold in (0, 1):
        aware = value.replace(tzinfo=timezone, fold=fold)
        utc_value = aware.astimezone(UTC)
        if utc_value.astimezone(timezone).replace(tzinfo=None) == value:
            candidates[utc_value] = aware
    if len(candidates) != 1:
        raise ValueError(f"ambiguous or invalid local timestamp in {timezone.key}")
    return next(iter(candidates)).replace(tzinfo=UTC)


def _row_payload(row: AttendanceImportRow) -> dict[str, Any]:
    return row.model_dump(mode="json")


def _candidate_score(
    record: AttendanceIntakeRecord, candidate: dict[str, Any]
) -> tuple[float, list[str]]:
    signals: list[str] = []
    score = 0.0
    candidate_name = _normalised_name(candidate["first_name"], candidate["last_name"])
    if record.normalised_email and record.normalised_email == _normalise_email(candidate["email"]):
        score = max(score, 0.98)
        signals.append("email_exact")
    if record.normalised_mobile and record.normalised_mobile == _normalise_phone(
        candidate["mobile"]
    ):
        score = max(score, 0.9)
        signals.append("mobile_exact")
    if record.normalised_name and candidate_name:
        name_score = difflib.SequenceMatcher(None, record.normalised_name, candidate_name).ratio()
        if name_score >= 0.45:
            score = max(score, name_score * 0.8)
            signals.append(f"name_similarity:{name_score:.2f}")
    return score, signals


def _candidate_targets(db: Session, record: AttendanceIntakeRecord) -> list[dict[str, Any]]:
    people = db.execute(
        text(
            "SELECT sd.id, m.first_name, m.last_name, m.mobile, sd.email "
            "FROM sevadar sd JOIN sangat m ON m.id = sd.sangat_id "
            "WHERE m.centre_id = :centre_id AND sd.status = 'Active' "
            "AND sd.deleted_at IS NULL AND m.deleted_at IS NULL "
            "ORDER BY sd.id LIMIT 500"
        ),
        {"centre_id": record.centre_id},
    ).all()
    targets = [
        {
            "target_kind": AttendanceSubjectKind.PERMANENT,
            "target_id": row[0],
            "first_name": row[1],
            "last_name": row[2],
            "mobile": row[3],
            "email": row[4],
        }
        for row in people
    ]
    temporary = db.exec(
        select(TemporaryAttendanceSubject).where(
            TemporaryAttendanceSubject.centre_id == record.centre_id,
            TemporaryAttendanceSubject.status == TemporarySubjectStatus.ACTIVE.value,
        )
    ).all()
    targets.extend(
        {
            "target_kind": AttendanceSubjectKind.TEMPORARY,
            "target_id": row.id,
            "first_name": row.first_name,
            "last_name": row.last_name,
            "mobile": row.mobile,
            "email": row.email,
        }
        for row in temporary[:500]
    )
    return targets


def _write_candidates(
    db: Session, record: AttendanceIntakeRecord
) -> list[AttendanceMatchCandidate]:
    candidates: list[AttendanceMatchCandidate] = []
    ranked: list[tuple[float, dict[str, Any], list[str]]] = []
    for target in _candidate_targets(db, record):
        score, signals = _candidate_score(record, target)
        if score >= 0.45 and signals:
            ranked.append((score, target, signals))
    ranked.sort(key=lambda item: (-item[0], item[1]["target_id"]))
    for score, target, signals in ranked[:10]:
        candidate = AttendanceMatchCandidate(
            intake_record_id=record.id,
            target_kind=target["target_kind"],
            target_id=target["target_id"],
            score=score,
            signals_json=_json(signals),
            algorithm_version=MATCH_ALGORITHM_VERSION,
            state=CandidateState.SUGGESTED,
            created_by=record.created_by,
            updated_by=record.updated_by,
        )
        db.add(candidate)
        candidates.append(candidate)
    return candidates


def _record_state(
    candidates: list[AttendanceMatchCandidate], warnings: list[str]
) -> IntakeRecordState:
    if warnings:
        return IntakeRecordState.INVALID
    if candidates:
        return IntakeRecordState.SUGGESTIONS_READY
    return IntakeRecordState.UNMATCHED


def _update_batch_terminal_state(db: Session, batch_id: str, *, now: datetime) -> None:
    batch = db.exec(
        select(AttendanceImportBatch).where(AttendanceImportBatch.id == batch_id).with_for_update()
    ).first()
    if batch is None:
        return
    states = db.exec(
        select(AttendanceIntakeRecord.state).where(AttendanceIntakeRecord.batch_id == batch_id)
    ).all()
    if not states or any(state not in TERMINAL_INTAKE_STATES for state in states):
        if batch.status == AttendanceImportBatchStatus.CLOSED:
            batch.status = AttendanceImportBatchStatus.READY
            batch.closed_at = None
            batch.published_at = None
            batch.row_version += 1
            db.add(batch)
        return
    if all(state == IntakeRecordState.PUBLISHED for state in states):
        batch.status = AttendanceImportBatchStatus.PUBLISHED
        batch.published_at = now
        batch.closed_at = now
    else:
        batch.status = AttendanceImportBatchStatus.CLOSED
        batch.closed_at = now
        batch.published_at = None
    batch.row_version += 1
    db.add(batch)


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


def _parse_csv_datetime(
    value: str, *, row_number: int, label: str, timezone: ZoneInfo | None
) -> tuple[datetime | None, str | None]:
    if not value:
        return None, None
    formats = ("%d/%m/%Y %H:%M", "%d/%m/%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S")
    for date_format in formats:
        try:
            parsed = datetime.strptime(value, date_format)
            if timezone is None:
                return None, f"timezone_required_{label}_time_row_{row_number}"
            return _local_csv_datetime(parsed, timezone), None
        except ValueError:
            continue
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            if timezone is None:
                return None, f"timezone_required_{label}_time_row_{row_number}"
            parsed = _local_csv_datetime(parsed, timezone)
        return parsed, None
    except ValueError:
        return None, f"invalid_{label}_time_row_{row_number}"


def parse_attendance_csv(
    raw_csv: bytes, *, timezone: ZoneInfo | None = None
) -> list[AttendanceImportRow]:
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
    headers = reader.fieldnames or []
    by_key: dict[str, str] = {}
    for header in headers:
        key = header.strip().casefold()
        if key in CSV_HEADER_MAP:
            field = CSV_HEADER_MAP[key]
            if field in by_key.values():
                raise ValueError(f"CSV contains duplicate header: {header}")
            by_key[field] = header
    missing = sorted(CSV_REQUIRED_FIELDS - set(by_key))
    if missing:
        expected = ", ".join(CSV_HEADER_MAP)
        raise ValueError(f"CSV headers missing: {', '.join(missing)}. Expected: {expected}")

    rows: list[AttendanceImportRow] = []
    seen_ids: set[str] = set()
    for row_number, raw_row in enumerate(reader, start=2):
        if row_number > MAX_IMPORT_ROWS + 1:
            raise ValueError(f"CSV contains more than {MAX_IMPORT_ROWS} rows")
        if None in raw_row:
            raise ValueError(f"CSV contains extra fields on row {row_number}")
        values = {field: (raw_row.get(header) or "").strip() for field, header in by_key.items()}
        values.update({field: "" for field in CSV_HEADER_MAP.values() if field not in values})
        source_id = values["source_row_reference"]
        warnings: list[str] = []
        if not source_id:
            source_id = f"row-{row_number}"
            warnings.append(f"missing_id_row_{row_number}")
        if source_id in seen_ids:
            raise ValueError(f"CSV contains duplicate ID: {source_id}")
        seen_ids.add(source_id)
        for field in ("first_name", "last_name", "mobile"):
            if not values[field]:
                warnings.append(f"missing_{field}_row_{row_number}")
        event_time, event_warning = _parse_csv_datetime(
            values["event_time"], row_number=row_number, label="checkin", timezone=timezone
        )
        event_end_time, end_warning = _parse_csv_datetime(
            values["event_end_time"], row_number=row_number, label="checkout", timezone=timezone
        )
        warnings.extend(item for item in (event_warning, end_warning) if item)
        if event_time is None:
            warnings.append(f"missing_checkin_time_row_{row_number}")
        payload = {
            (key.strip() if key is not None else ""): (value or "").strip()
            for key, value in raw_row.items()
            if key is not None
        }
        rows.append(
            AttendanceImportRow(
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
                event_time=event_time,
                event_end_time=event_end_time,
                logical_event_key=source_id,
                parser_warnings=warnings,
                payload=payload,
            )
        )
    if not rows:
        raise ValueError("CSV contains no attendance rows")
    return rows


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


def create_import_batch(
    db: Session,
    *,
    body: AttendanceImportBatchCreate,
    actor_id: str,
    source_file_hash: str | None = None,
    source_filename: str | None = None,
) -> AttendanceImportBatch:
    centre = db.get(Centre, body.centre_id)
    if centre is None:
        raise HTTPException(status_code=422, detail="centre_id not found")
    source_hash = source_file_hash or _batch_hash(body)
    existing = db.exec(
        select(AttendanceImportBatch).where(
            AttendanceImportBatch.centre_id == body.centre_id,
            AttendanceImportBatch.source_issuer == body.source_issuer,
            AttendanceImportBatch.source_revision == body.source_revision,
        )
    ).first()
    if existing is not None:
        if existing.source_file_hash == source_hash:
            return existing
        raise HTTPException(
            status_code=409, detail="Source revision already contains different data"
        )
    batch = AttendanceImportBatch(
        source_system=body.source_system,
        source_issuer=body.source_issuer,
        source_file_hash=source_hash,
        source_revision=body.source_revision,
        centre_id=body.centre_id,
        intent=body.intent,
        status=AttendanceImportBatchStatus.RECEIVED,
        row_count=len(body.rows),
        manifest_json=_json(
            {
                "rows": len(body.rows),
                "hash": source_hash,
                "filename": source_filename,
                "format": "csv" if source_file_hash else "structured",
            }
        ),
        actor_user_id=actor_id,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(batch)
    db.flush()
    valid = 0
    invalid = 0
    for row in body.rows:
        warnings = list(row.parser_warnings)
        event_time = _event_value(row.event_time)
        event_end = _event_value(row.event_end_time)
        if event_time is None:
            warnings.append("retention_unknown")
        if event_time and event_end and event_end < event_time:
            warnings.append("event_end_before_event_time")
        if source_file_hash and row.centre_location:
            centre_values = {
                _normalise_text(centre.name),
                _normalise_text(centre.code),
            }
            if _normalise_text(row.centre_location) not in centre_values:
                warnings.append("centre_location_mismatch")
        payload = _row_payload(row)
        record = AttendanceIntakeRecord(
            batch_id=batch.id,
            centre_id=body.centre_id,
            source_row_reference=row.source_row_reference,
            source_revision=body.source_revision,
            raw_first_name=row.first_name,
            raw_last_name=row.last_name,
            raw_mobile=row.mobile,
            raw_email=row.email,
            raw_centre_location=row.centre_location,
            raw_vaccination_status=row.vaccination_status,
            raw_visitor_status=row.visitor_status,
            raw_company_name=row.company_name,
            raw_signed_declaration=row.signed_declaration,
            normalised_name=_normalised_name(row.first_name, row.last_name) or None,
            normalised_mobile=_normalise_phone(row.mobile) or None,
            normalised_email=_normalise_email(row.email) or None,
            raw_payload_json=_json(payload),
            content_hash=_hash(payload),
            validation_warnings_json=_json(warnings),
            event_time=event_time,
            event_end_time=event_end,
            logical_event_key=row.logical_event_key
            or f"{body.source_issuer}:{body.source_revision}:{row.source_row_reference}",
            state=IntakeRecordState.RECEIVED,
            purge_after=utc_now() + timedelta(days=30 if event_time is None else 365),
            created_by=actor_id,
            updated_by=actor_id,
        )
        db.add(record)
        db.flush()
        candidates = _write_candidates(db, record) if not warnings else []
        record.state = _record_state(candidates, warnings)
        record.updated_at = utc_now()
        if warnings:
            invalid += 1
        else:
            valid += 1
    batch.valid_count = valid
    batch.invalid_count = invalid
    batch.status = (
        AttendanceImportBatchStatus.INVALID
        if invalid == len(body.rows)
        else AttendanceImportBatchStatus.READY
    )
    batch.validated_at = utc_now()
    audit_service.record_audit(
        db,
        entity_type="attendance_import_batch",
        entity_id=batch.id,
        action="attendance.import.receive",
        actor_id=actor_id,
        centre_id=batch.centre_id,
        field="status",
        old_value=None,
        new_value={"rows": batch.row_count, "valid": valid, "invalid": invalid},
    )
    db.commit()
    db.refresh(batch)
    return batch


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
    try:
        rows = parse_attendance_csv(raw_csv, timezone=centre_timezone(db, form.centre_id))
        body = AttendanceImportBatchCreate(**form.model_dump(), rows=rows)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return create_import_batch(
        db,
        body=body,
        actor_id=actor_id,
        source_file_hash=hashlib.sha256(raw_csv).hexdigest(),
        source_filename=filename,
    )


def decide_record(
    db: Session,
    *,
    record_id: str,
    body: AttendanceDecisionCommand,
    actor_id: str,
    commit: bool = True,
) -> AttendanceReconciliationDecision:
    record = db.get(AttendanceIntakeRecord, record_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Intake record not found")
    if record.state == IntakeRecordState.INVALID:
        raise HTTPException(
            status_code=409, detail="Invalid intake record cannot receive a decision"
        )
    decision_key = _hash(body.idempotency_key)
    payload_hash = _decision_payload_hash(body)
    existing = db.exec(
        select(AttendanceReconciliationDecision).where(
            AttendanceReconciliationDecision.decision_key == decision_key
        )
    ).first()
    if existing is not None:
        if existing.intake_record_id != record_id:
            raise HTTPException(status_code=409, detail="Decision key belongs to another record")
        if existing.payload_hash != payload_hash:
            raise HTTPException(status_code=409, detail="Decision idempotency payload changed")
        return existing
    if record.row_version != body.expected_row_version:
        raise HTTPException(status_code=409, detail="Intake record changed; refresh review")
    if record.purged_at is not None:
        raise HTTPException(status_code=409, detail="Purged intake record cannot be changed")
    editable_states = {
        IntakeRecordState.RECEIVED,
        IntakeRecordState.UNMATCHED,
        IntakeRecordState.SUGGESTIONS_READY,
    }
    if body.decision == ReconciliationDecisionType.UNDO:
        if record.current_decision_id is None or record.state not in {
            IntakeRecordState.MATCHED,
            IntakeRecordState.TEMPORARY_SUBJECT,
            IntakeRecordState.NEEDS_INFORMATION,
            IntakeRecordState.NOT_A_MATCH,
            IntakeRecordState.REJECTED,
        }:
            raise HTTPException(status_code=409, detail="Intake record cannot be reopened")
    elif record.state not in editable_states:
        raise HTTPException(status_code=409, detail="Intake record requires an explicit reopen")
    if (
        body.decision == ReconciliationDecisionType.MATCHED
        and body.target_kind is not AttendanceSubjectKind.PERMANENT
    ):
        raise HTTPException(status_code=422, detail="MATCHED decisions require a permanent target")
    if (
        body.decision
        in {
            ReconciliationDecisionType.NOT_A_MATCH,
            ReconciliationDecisionType.NEEDS_INFORMATION,
            ReconciliationDecisionType.REJECTED,
            ReconciliationDecisionType.UNDO,
        }
        and not (body.reason or "").strip()
    ):
        raise HTTPException(status_code=422, detail="A reason is required for this decision")
    if (
        body.decision == ReconciliationDecisionType.TEMPORARY_SUBJECT
        and body.target_kind is not AttendanceSubjectKind.TEMPORARY
    ):
        raise HTTPException(
            status_code=422,
            detail="TEMPORARY_SUBJECT decisions require a temporary target",
        )
    if body.decision not in {
        ReconciliationDecisionType.MATCHED,
        ReconciliationDecisionType.TEMPORARY_SUBJECT,
    } and (body.target_kind is not None or body.target_id is not None):
        raise HTTPException(status_code=422, detail="This decision must not include a target")
    next_state = {
        ReconciliationDecisionType.MATCHED: IntakeRecordState.MATCHED,
        ReconciliationDecisionType.TEMPORARY_SUBJECT: IntakeRecordState.TEMPORARY_SUBJECT,
        ReconciliationDecisionType.NEEDS_INFORMATION: IntakeRecordState.NEEDS_INFORMATION,
        ReconciliationDecisionType.NOT_A_MATCH: IntakeRecordState.NOT_A_MATCH,
        ReconciliationDecisionType.REJECTED: IntakeRecordState.REJECTED,
        ReconciliationDecisionType.UNDO: (
            IntakeRecordState.SUGGESTIONS_READY
            if db.exec(
                select(AttendanceMatchCandidate.id).where(
                    AttendanceMatchCandidate.intake_record_id == record.id
                )
            ).first()
            else IntakeRecordState.UNMATCHED
        ),
    }[body.decision]
    savepoint = db.begin_nested()
    try:
        target_id = body.target_id
        if body.decision == ReconciliationDecisionType.UNDO:
            previous_decision = db.get(AttendanceReconciliationDecision, record.current_decision_id)
            if previous_decision is not None:
                _cleanup_auto_temporary_subject(db, record, previous_decision, actor_id=actor_id)
        if body.decision in {
            ReconciliationDecisionType.MATCHED,
            ReconciliationDecisionType.TEMPORARY_SUBJECT,
        }:
            if body.target_kind is None:
                raise HTTPException(status_code=422, detail="target_kind is required")
            if target_id is None and body.decision == ReconciliationDecisionType.TEMPORARY_SUBJECT:
                collected_at = record.event_time or utc_now()
                subject = TemporaryAttendanceSubject(
                    centre_id=record.centre_id,
                    first_name=record.raw_first_name,
                    last_name=record.raw_last_name,
                    mobile=record.raw_mobile,
                    email=record.raw_email,
                    source_reference=f"{record.batch_id}:{record.source_row_reference}",
                    collected_at=collected_at,
                    review_due_at=as_utc(collected_at) + timedelta(days=365),
                    created_by=actor_id,
                    updated_by=actor_id,
                )
                db.add(subject)
                db.flush()
                target_id = subject.id
            _assert_target(db, record.centre_id, body.target_kind, target_id)
        decision = AttendanceReconciliationDecision(
            intake_record_id=record.id,
            decision=body.decision,
            target_kind=body.target_kind,
            target_id=target_id,
            expected_row_version=body.expected_row_version,
            row_version_after=body.expected_row_version + 1,
            decision_key=decision_key,
            payload_hash=payload_hash,
            reason=body.reason,
            previous_decision_id=record.current_decision_id,
            evidence_snapshot_json=_json(_candidate_snapshot(db, record.id)),
            actor_user_id=actor_id,
            created_by=actor_id,
            updated_by=actor_id,
        )
        db.add(decision)
        db.flush()
        changed = db.execute(
            update(AttendanceIntakeRecord)
            .where(
                AttendanceIntakeRecord.id == record.id,
                AttendanceIntakeRecord.row_version == body.expected_row_version,
                AttendanceIntakeRecord.state.notin_(
                    [
                        IntakeRecordState.INVALID,
                        IntakeRecordState.PUBLISHED,
                        IntakeRecordState.SUPERSEDED,
                        IntakeRecordState.WITHDRAWN,
                    ]
                ),
            )
            .values(
                state=next_state,
                row_version=body.expected_row_version + 1,
                current_decision_id=decision.id,
                updated_by=actor_id,
            )
        ).rowcount
        if changed != 1:
            raise HTTPException(status_code=409, detail="Intake record changed; refresh review")
        _update_batch_terminal_state(db, record.batch_id, now=utc_now())
        audit_service.record_audit(
            db,
            entity_type="attendance_intake_record",
            entity_id=record.id,
            action="attendance.import.decision",
            actor_id=actor_id,
            centre_id=record.centre_id,
            field="state",
            old_value=None,
            new_value={"decision": body.decision.value, "target_id": target_id},
        )
        savepoint.commit()
    except IntegrityError:
        savepoint.rollback()
        existing = db.exec(
            select(AttendanceReconciliationDecision).where(
                AttendanceReconciliationDecision.decision_key == decision_key
            )
        ).first()
        if existing is None:
            raise
        if existing.intake_record_id != record_id:
            raise HTTPException(status_code=409, detail="Decision key belongs to another record")
        if existing.payload_hash != payload_hash:
            raise HTTPException(status_code=409, detail="Decision idempotency payload changed")
        return existing
    except Exception:
        savepoint.rollback()
        raise
    if commit:
        db.commit()
        db.refresh(decision)
    return decision


def _cleanup_auto_temporary_subject(
    db: Session,
    record: AttendanceIntakeRecord,
    decision: AttendanceReconciliationDecision,
    *,
    actor_id: str,
) -> None:
    if decision.target_kind is not AttendanceSubjectKind.TEMPORARY or decision.target_id is None:
        return
    subject = db.get(TemporaryAttendanceSubject, decision.target_id)
    source_reference = f"{record.batch_id}:{record.source_row_reference}"
    if subject is None or subject.source_reference != source_reference:
        return
    other_decision = db.exec(
        select(AttendanceReconciliationDecision.id).where(
            AttendanceReconciliationDecision.target_kind == AttendanceSubjectKind.TEMPORARY,
            AttendanceReconciliationDecision.target_id == subject.id,
            AttendanceReconciliationDecision.id != decision.id,
        )
    ).first()
    assignment = db.exec(
        select(TemporaryCardAssignment.id)
        .where(TemporaryCardAssignment.temporary_subject_id == subject.id)
        .limit(1)
    ).first()
    attendance = db.exec(
        select(TemporarySubjectAttendance.id)
        .where(TemporarySubjectAttendance.temporary_subject_id == subject.id)
        .limit(1)
    ).first()
    if other_decision is not None or assignment is not None or attendance is not None:
        return
    previous_status = subject.status
    subject.status = TemporarySubjectStatus.ENDED.value
    subject.first_name = None
    subject.last_name = None
    subject.mobile = None
    subject.email = None
    subject.notes = None
    subject.source_reference = None
    subject.review_due_at = None
    subject.purged_at = utc_now()
    subject.revision += 1
    db.add(subject)
    audit_service.record_registered(
        db,
        action="temp.subject.redact",
        entity_type="temporary_attendance_subject",
        entity_id=subject.id,
        actor_id=actor_id,
        centre_id=subject.centre_id,
        field="status",
        old_value=previous_status,
        new_value=TemporarySubjectStatus.ENDED.value,
        reason="Automatic temporary subject cleanup after undo",
    )


def _decision_payload_hash(body: AttendanceDecisionCommand) -> str:
    return _hash(
        {
            "expected_row_version": body.expected_row_version,
            "decision": body.decision.value,
            "target_kind": body.target_kind.value if body.target_kind else None,
            "target_id": body.target_id,
            "reason": body.reason,
        }
    )


def _assert_target(
    db: Session,
    centre_id: str,
    target_kind: AttendanceSubjectKind,
    target_id: str | None,
) -> None:
    if target_id is None:
        raise HTTPException(status_code=422, detail="target_id is required")
    if target_kind is AttendanceSubjectKind.TEMPORARY:
        subject = db.get(TemporaryAttendanceSubject, target_id)
        if (
            subject is None
            or subject.centre_id != centre_id
            or subject.status != TemporarySubjectStatus.ACTIVE.value
        ):
            raise HTTPException(status_code=422, detail="Temporary target is outside centre scope")
        return
    row = db.execute(
        text(
            "SELECT sd.id FROM sevadar sd JOIN sangat m ON m.id = sd.sangat_id "
            "WHERE sd.id = :id AND m.centre_id = :centre_id AND sd.status = 'ACTIVE' "
            "AND sd.deleted_at IS NULL AND m.deleted_at IS NULL"
        ),
        {"id": target_id, "centre_id": centre_id},
    ).first()
    if row is None:
        raise HTTPException(status_code=422, detail="Permanent target is outside centre scope")


def _candidate_snapshot(db: Session, record_id: str) -> list[dict[str, Any]]:
    candidates = db.exec(
        select(AttendanceMatchCandidate).where(
            AttendanceMatchCandidate.intake_record_id == record_id
        )
    ).all()
    return [
        {
            "target_kind": candidate.target_kind.value,
            "target_id": candidate.target_id,
            "score": candidate.score,
            "signals": json.loads(candidate.signals_json),
            "algorithm_version": candidate.algorithm_version,
        }
        for candidate in candidates
    ]


def publish_record(db: Session, *, record_id: str, actor_id: str) -> dict[str, Any]:
    record = db.exec(
        select(AttendanceIntakeRecord)
        .where(AttendanceIntakeRecord.id == record_id)
        .with_for_update()
    ).first()
    if record is None:
        raise HTTPException(status_code=404, detail="Intake record not found")
    if record.state == IntakeRecordState.INVALID:
        raise HTTPException(status_code=409, detail="Invalid intake record cannot be published")
    link = db.exec(
        select(AttendanceSubjectLink).where(AttendanceSubjectLink.intake_record_id == record_id)
    ).first()
    if link is not None:
        return {"record_id": record_id, "attendance_id": link.attendance_id, "replayed": True}
    decision = db.get(AttendanceReconciliationDecision, record.current_decision_id)
    if decision is None or decision.target_kind is None or decision.target_id is None:
        raise HTTPException(status_code=409, detail="Record has no publishable subject decision")
    if record.state not in {IntakeRecordState.MATCHED, IntakeRecordState.TEMPORARY_SUBJECT}:
        raise HTTPException(status_code=409, detail="Record is not ready for publication")
    batch = db.get(AttendanceImportBatch, record.batch_id)
    if batch is None:
        raise HTTPException(status_code=409, detail="Import batch not found")
    duplicate = _published_duplicate(db, record, batch.source_issuer)
    if duplicate is not None:
        raise HTTPException(
            status_code=409,
            detail="Attendance event is already linked to another intake record",
        )
    if record.event_time is None:
        raise HTTPException(status_code=409, detail="Record has no event time")
    previous_state = record.state
    event_time = _event_value(record.event_time)
    event_end_time = _event_value(record.event_end_time)
    local_day = (
        event_time.replace(tzinfo=UTC).astimezone(centre_timezone(db, record.centre_id)).date()
    )
    savepoint = db.begin_nested()
    try:
        if decision.target_kind is AttendanceSubjectKind.PERMANENT:
            attendance = SevadarAttendance(
                sevadar_id=decision.target_id,
                centre_id=record.centre_id,
                event_time=event_time,
                start_time=event_time,
                end_time=event_end_time,
                event_end_time=event_end_time,
                business_day=local_day,
                source=AttendanceSource.IMPORT,
                capture_method=AttendanceCaptureMethod.IMPORT,
                provenance_confidence=AttendanceProvenanceConfidence.LIKELY,
                recorded_at=utc_now(),
                import_batch_id=record.batch_id,
                source_issuer=batch.source_issuer,
                logical_event_key=record.logical_event_key,
                created_by=actor_id,
                updated_by=actor_id,
            )
        else:
            attendance = TemporarySubjectAttendance(
                temporary_subject_id=decision.target_id,
                centre_id=record.centre_id,
                event_time=event_time,
                start_time=event_time,
                end_time=event_end_time,
                event_end_time=event_end_time,
                business_day=local_day,
                source=AttendanceSource.IMPORT,
                capture_method=AttendanceCaptureMethod.IMPORT,
                provenance_confidence=AttendanceProvenanceConfidence.LIKELY,
                recorded_at=utc_now(),
                import_batch_id=record.batch_id,
                source_issuer=batch.source_issuer,
                source_row_reference=record.source_row_reference,
                logical_event_key=record.logical_event_key,
                created_by=actor_id,
                updated_by=actor_id,
            )
        db.add(attendance)
        db.flush()
        subject_link = AttendanceSubjectLink(
            intake_record_id=record.id,
            centre_id=record.centre_id,
            source_issuer=batch.source_issuer,
            logical_event_key=record.logical_event_key,
            attendance_id=attendance.id,
            subject_kind=decision.target_kind,
            subject_id=decision.target_id,
            source_decision_id=decision.id,
            created_by=actor_id,
            updated_by=actor_id,
        )
        db.add(subject_link)
        db.flush()
        if isinstance(attendance, TemporarySubjectAttendance):
            attendance.subject_link_id = subject_link.id
            db.add(attendance)
        changed = db.execute(
            update(AttendanceIntakeRecord)
            .where(
                AttendanceIntakeRecord.id == record.id,
                AttendanceIntakeRecord.row_version == record.row_version,
                AttendanceIntakeRecord.current_decision_id == decision.id,
                AttendanceIntakeRecord.state.in_(
                    [IntakeRecordState.MATCHED, IntakeRecordState.TEMPORARY_SUBJECT]
                ),
            )
            .values(
                state=IntakeRecordState.PUBLISHED,
                row_version=record.row_version + 1,
                updated_by=actor_id,
            )
        ).rowcount
        if changed != 1:
            raise HTTPException(status_code=409, detail="Intake decision changed; refresh review")
        _update_batch_terminal_state(db, batch.id, now=utc_now())
        audit_service.record_audit(
            db,
            entity_type="attendance_import_record",
            entity_id=record.id,
            action="attendance.import.publish",
            actor_id=actor_id,
            centre_id=record.centre_id,
            field="state",
            old_value=previous_state.value,
            new_value=IntakeRecordState.PUBLISHED.value,
        )
        savepoint.commit()
    except IntegrityError:
        savepoint.rollback()
        duplicate = _published_duplicate(db, record, batch.source_issuer)
        if duplicate is None:
            raise HTTPException(
                status_code=409,
                detail="Attendance record conflicts with an existing session",
            )
        if duplicate.intake_record_id != record_id:
            raise HTTPException(
                status_code=409,
                detail="Attendance event is already linked to another intake record",
            )
        return {"record_id": record_id, "attendance_id": duplicate.attendance_id, "replayed": True}
    except Exception:
        savepoint.rollback()
        raise
    db.commit()
    return {"record_id": record.id, "attendance_id": attendance.id, "replayed": False}


def _published_duplicate(
    db: Session, record: AttendanceIntakeRecord, source_issuer: str
) -> AttendanceSubjectLink | None:
    duplicate = db.exec(
        select(AttendanceSubjectLink).where(
            AttendanceSubjectLink.centre_id == record.centre_id,
            AttendanceSubjectLink.source_issuer == source_issuer,
            AttendanceSubjectLink.logical_event_key == record.logical_event_key,
        )
    ).first()
    if duplicate is not None:
        return duplicate
    return db.exec(
        select(AttendanceSubjectLink)
        .join(
            AttendanceIntakeRecord,
            AttendanceIntakeRecord.id == AttendanceSubjectLink.intake_record_id,
        )
        .join(AttendanceImportBatch, AttendanceImportBatch.id == AttendanceIntakeRecord.batch_id)
        .where(
            AttendanceIntakeRecord.centre_id == record.centre_id,
            AttendanceImportBatch.source_issuer == source_issuer,
            AttendanceIntakeRecord.logical_event_key == record.logical_event_key,
        )
    ).first()


def preview_bulk_assignment(
    db: Session,
    *,
    body: AttendanceBulkPreviewCommand,
    actor_id: str,
) -> AttendanceBulkOperation:
    if len(set(body.record_ids)) != len(body.record_ids):
        raise HTTPException(status_code=422, detail="record_ids must be unique")
    if len(body.record_ids) > MAX_BULK_ROWS:
        raise HTTPException(status_code=413, detail="Bulk assignment is limited to 5,000 rows")
    payload = body.model_dump(mode="json")
    payload_hash = _hash(payload)
    key_digest = _hash(body.idempotency_key)
    existing = db.exec(
        select(AttendanceBulkOperation).where(
            AttendanceBulkOperation.centre_id == body.centre_id,
            AttendanceBulkOperation.idempotency_key_digest == key_digest,
        )
    ).first()
    if existing is not None:
        if existing.payload_hash != payload_hash:
            raise HTTPException(status_code=409, detail="Bulk idempotency payload changed")
        return existing
    _assert_target(db, body.centre_id, body.target_kind, body.target_id)
    records = db.exec(
        select(AttendanceIntakeRecord).where(
            AttendanceIntakeRecord.centre_id == body.centre_id,
            AttendanceIntakeRecord.id.in_(body.record_ids),
        )
    ).all()
    by_id = {record.id: record for record in records}
    missing = [record_id for record_id in body.record_ids if record_id not in by_id]
    if missing:
        raise HTTPException(
            status_code=422, detail={"message": "Rows outside centre scope", "ids": missing}
        )
    snapshot = {record.id: record.row_version for record in records}
    operation = AttendanceBulkOperation(
        centre_id=body.centre_id,
        actor_user_id=actor_id,
        status=AttendanceBulkOperationStatus.PENDING,
        idempotency_key_digest=key_digest,
        payload_hash=payload_hash,
        selection_json=_json(
            {
                "record_ids": body.record_ids,
                "versions": snapshot,
                "target_kind": body.target_kind.value,
                "target_id": body.target_id,
            }
        ),
        reason=body.reason,
        expires_at=utc_now() + BULK_PREVIEW_TTL,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(operation)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        replay = db.exec(
            select(AttendanceBulkOperation).where(
                AttendanceBulkOperation.centre_id == body.centre_id,
                AttendanceBulkOperation.idempotency_key_digest == key_digest,
            )
        ).first()
        if replay is not None:
            if replay.payload_hash != payload_hash:
                raise HTTPException(
                    status_code=409,
                    detail="Bulk idempotency payload changed",
                ) from exc
            return replay
        raise HTTPException(
            status_code=409,
            detail="Bulk preview conflicted with another request",
        ) from exc
    for chunk_number, start in enumerate(range(0, len(body.record_ids), MAX_BULK_CHUNK_ROWS)):
        db.add(
            AttendanceBulkChunk(
                operation_id=operation.id,
                chunk_number=chunk_number,
                row_ids_json=_json(body.record_ids[start : start + MAX_BULK_CHUNK_ROWS]),
                status=AttendanceBulkChunkStatus.PENDING,
                created_by=actor_id,
                updated_by=actor_id,
            )
        )
    db.commit()
    audit_service.record_audit(
        db,
        entity_type="attendance_bulk_operation",
        entity_id=operation.id,
        action="attendance.bulk.preview",
        actor_id=actor_id,
        centre_id=body.centre_id,
        field="status",
        old_value=None,
        new_value={"row_count": len(body.record_ids), "payload_hash": payload_hash},
    )
    db.commit()
    db.refresh(operation)
    return operation


def apply_bulk_assignment(
    db: Session,
    *,
    body: AttendanceBulkApplyCommand,
    actor_id: str,
) -> AttendanceBulkOperation:
    operation = db.get(AttendanceBulkOperation, body.operation_id)
    if operation is None:
        raise HTTPException(status_code=404, detail="Bulk operation not found")
    if operation.payload_hash != body.payload_hash:
        raise HTTPException(status_code=409, detail="Bulk preview payload changed")
    if operation.status in {
        AttendanceBulkOperationStatus.COMPLETED,
        AttendanceBulkOperationStatus.COMPLETED_WITH_CONFLICTS,
    }:
        return operation
    if operation.status in {
        AttendanceBulkOperationStatus.CANCELLED,
        AttendanceBulkOperationStatus.EXPIRED,
    }:
        raise HTTPException(status_code=409, detail="Bulk operation is no longer active")
    now = utc_now()
    if operation.expires_at <= now:
        changed = db.execute(
            update(AttendanceBulkOperation)
            .where(
                AttendanceBulkOperation.id == operation.id,
                AttendanceBulkOperation.status.in_(
                    [
                        AttendanceBulkOperationStatus.PENDING,
                        AttendanceBulkOperationStatus.RUNNING,
                    ]
                ),
                AttendanceBulkOperation.expires_at <= now,
            )
            .values(status=AttendanceBulkOperationStatus.EXPIRED, updated_by=actor_id)
        ).rowcount
        if changed == 1:
            db.commit()
        else:
            db.rollback()
            db.refresh(operation)
            if operation.status in {
                AttendanceBulkOperationStatus.COMPLETED,
                AttendanceBulkOperationStatus.COMPLETED_WITH_CONFLICTS,
            }:
                return operation
        raise HTTPException(status_code=409, detail="Bulk preview expired")
    snapshot = json.loads(operation.selection_json)
    target_kind = AttendanceSubjectKind(snapshot["target_kind"])
    if operation.status == AttendanceBulkOperationStatus.PENDING:
        changed = db.execute(
            update(AttendanceBulkOperation)
            .where(
                AttendanceBulkOperation.id == operation.id,
                AttendanceBulkOperation.status == AttendanceBulkOperationStatus.PENDING,
                AttendanceBulkOperation.expires_at > now,
            )
            .values(status=AttendanceBulkOperationStatus.RUNNING, updated_by=actor_id)
        ).rowcount
        if changed != 1:
            db.rollback()
            db.refresh(operation)
            if operation.status == AttendanceBulkOperationStatus.EXPIRED:
                raise HTTPException(status_code=409, detail="Bulk preview expired")
            if operation.status != AttendanceBulkOperationStatus.RUNNING:
                return operation
        else:
            db.commit()
            db.refresh(operation)

    if operation.expires_at <= utc_now():
        changed = db.execute(
            update(AttendanceBulkOperation)
            .where(
                AttendanceBulkOperation.id == operation.id,
                AttendanceBulkOperation.status == AttendanceBulkOperationStatus.RUNNING,
                AttendanceBulkOperation.expires_at <= utc_now(),
            )
            .values(status=AttendanceBulkOperationStatus.EXPIRED, updated_by=actor_id)
        ).rowcount
        if changed == 1:
            db.commit()
        else:
            db.rollback()
        raise HTTPException(status_code=409, detail="Bulk preview expired")

    chunks = db.exec(
        select(AttendanceBulkChunk)
        .where(
            AttendanceBulkChunk.operation_id == operation.id,
            or_(
                AttendanceBulkChunk.status == AttendanceBulkChunkStatus.PENDING,
                and_(
                    AttendanceBulkChunk.status == AttendanceBulkChunkStatus.LEASED,
                    AttendanceBulkChunk.lease_expires_at <= utc_now(),
                ),
            ),
        )
        .order_by(AttendanceBulkChunk.chunk_number)
    ).all()
    conflicts: list[str] = []
    for chunk in chunks:
        chunk_conflicts = _apply_bulk_chunk(
            db,
            operation=operation,
            chunk=chunk,
            snapshot=snapshot,
            target_kind=target_kind,
            actor_id=actor_id,
        )
        if chunk_conflicts is not None:
            conflicts.extend(chunk_conflicts)

    now = utc_now()
    if operation.expires_at <= now:
        changed = db.execute(
            update(AttendanceBulkOperation)
            .where(
                AttendanceBulkOperation.id == operation.id,
                AttendanceBulkOperation.status == AttendanceBulkOperationStatus.RUNNING,
                AttendanceBulkOperation.expires_at <= now,
            )
            .values(status=AttendanceBulkOperationStatus.EXPIRED, updated_by=actor_id)
        ).rowcount
        if changed == 1:
            db.commit()
        else:
            db.rollback()
        raise HTTPException(status_code=409, detail="Bulk preview expired")

    remaining = db.exec(
        select(AttendanceBulkChunk).where(
            AttendanceBulkChunk.operation_id == operation.id,
            AttendanceBulkChunk.status.in_(
                [AttendanceBulkChunkStatus.PENDING, AttendanceBulkChunkStatus.LEASED]
            ),
        )
    ).first()
    all_conflicts = _bulk_conflicts(db, operation.id)
    final_status = (
        AttendanceBulkOperationStatus.COMPLETED_WITH_CONFLICTS
        if all_conflicts
        else AttendanceBulkOperationStatus.COMPLETED
    )
    if remaining is not None:
        final_status = AttendanceBulkOperationStatus.RUNNING
    result_json = _json({"conflicts": all_conflicts or conflicts})
    changed = db.execute(
        update(AttendanceBulkOperation)
        .where(
            AttendanceBulkOperation.id == operation.id,
            AttendanceBulkOperation.status == AttendanceBulkOperationStatus.RUNNING,
            AttendanceBulkOperation.expires_at > now,
        )
        .values(status=final_status, result_json=result_json, updated_by=actor_id)
    ).rowcount
    if changed != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="Bulk operation changed or expired; refresh")
    audit_service.record_audit(
        db,
        entity_type="attendance_bulk_operation",
        entity_id=operation.id,
        action="attendance.bulk.apply",
        actor_id=actor_id,
        centre_id=operation.centre_id,
        field="status",
        old_value=AttendanceBulkOperationStatus.RUNNING.value,
        new_value=final_status.value,
    )
    db.commit()
    db.refresh(operation)
    return operation


def _claim_bulk_chunk(db: Session, *, operation_id: str, chunk_id: str, owner: str) -> int | None:
    now = utc_now()
    operation = db.get(AttendanceBulkOperation, operation_id)
    if operation is None or operation.status != AttendanceBulkOperationStatus.RUNNING:
        return None
    changed = db.execute(
        text(
            "UPDATE attendance_bulk_chunk SET status = 'LEASED', lease_owner = :owner, "
            "lease_expires_at = :lease_expires_at, updated_at = :now, "
            "fence = :fence WHERE id = :chunk_id AND operation_id = :operation_id "
            "AND status = 'PENDING' "
            "AND EXISTS (SELECT 1 FROM attendance_bulk_operation "
            "WHERE id = :operation_id AND status = 'RUNNING' AND fence = :fence "
            "AND expires_at > :now)"
        ),
        {
            "chunk_id": chunk_id,
            "operation_id": operation_id,
            "owner": owner,
            "lease_expires_at": now + timedelta(minutes=10),
            "fence": operation.fence,
            "now": now,
        },
    ).rowcount
    if changed == 1:
        fence = operation.fence
        db.commit()
        return fence

    changed = db.execute(
        text(
            "UPDATE attendance_bulk_operation SET fence = fence + 1 "
            "WHERE id = :operation_id AND status = 'RUNNING' AND EXISTS ("
            "SELECT 1 FROM attendance_bulk_chunk WHERE id = :chunk_id "
            "AND operation_id = :operation_id AND status = 'LEASED' "
            "AND lease_expires_at <= :now)"
        ),
        {"operation_id": operation_id, "chunk_id": chunk_id, "now": now},
    ).rowcount
    if changed != 1:
        db.rollback()
        return None
    db.refresh(operation)
    changed = db.execute(
        text(
            "UPDATE attendance_bulk_chunk SET status = 'LEASED', lease_owner = :owner, "
            "lease_expires_at = :lease_expires_at, fence = :fence, updated_at = :now "
            "WHERE id = :chunk_id AND operation_id = :operation_id AND status = 'LEASED' "
            "AND lease_expires_at <= :now AND EXISTS ("
            "SELECT 1 FROM attendance_bulk_operation WHERE id = :operation_id "
            "AND status = 'RUNNING' AND fence = :fence AND expires_at > :now)"
        ),
        {
            "chunk_id": chunk_id,
            "operation_id": operation_id,
            "owner": owner,
            "lease_expires_at": now + timedelta(minutes=10),
            "fence": operation.fence,
            "now": now,
        },
    ).rowcount
    if changed != 1:
        db.rollback()
        return None
    fence = operation.fence
    db.commit()
    return fence


def _settle_bulk_chunk(
    db: Session,
    *,
    operation_id: str,
    chunk_id: str,
    owner: str,
    fence: int,
    status: AttendanceBulkChunkStatus,
    conflicts: list[str],
) -> bool:
    now = utc_now()
    changed = db.execute(
        text(
            "UPDATE attendance_bulk_chunk SET status = :status, outcome_json = :outcome, "
            "updated_at = :now WHERE id = :chunk_id AND operation_id = :operation_id "
            "AND status = 'LEASED' AND lease_owner = :owner AND fence = :fence "
            "AND lease_expires_at > :now AND EXISTS ("
            "SELECT 1 FROM attendance_bulk_operation WHERE id = :operation_id "
            "AND status = 'RUNNING' AND fence = :fence AND expires_at > :now)"
        ),
        {
            "status": status.value,
            "outcome": _json({"conflicts": conflicts}),
            "now": now,
            "chunk_id": chunk_id,
            "operation_id": operation_id,
            "owner": owner,
            "fence": fence,
        },
    ).rowcount
    return changed == 1


def _apply_bulk_chunk(
    db: Session,
    *,
    operation: AttendanceBulkOperation,
    chunk: AttendanceBulkChunk,
    snapshot: dict[str, Any],
    target_kind: AttendanceSubjectKind,
    actor_id: str,
) -> list[str] | None:
    fence = _claim_bulk_chunk(db, operation_id=operation.id, chunk_id=chunk.id, owner=actor_id)
    if fence is None:
        return None
    chunk_conflicts: list[str] = []
    savepoint = db.begin_nested()
    try:
        for record_id in json.loads(chunk.row_ids_json):
            record = db.get(AttendanceIntakeRecord, record_id)
            expected_version = snapshot["versions"].get(record_id)
            if record is None or record.row_version != expected_version:
                chunk_conflicts.append(record_id)
                continue
            try:
                decide_record(
                    db,
                    record_id=record_id,
                    body=AttendanceDecisionCommand(
                        expected_row_version=expected_version,
                        decision=(
                            ReconciliationDecisionType.MATCHED
                            if target_kind is AttendanceSubjectKind.PERMANENT
                            else ReconciliationDecisionType.TEMPORARY_SUBJECT
                        ),
                        target_kind=target_kind,
                        target_id=snapshot["target_id"],
                        reason=operation.reason,
                        idempotency_key=f"{operation.id}:{record_id}",
                    ),
                    actor_id=actor_id,
                    commit=False,
                )
            except HTTPException:
                chunk_conflicts.append(record_id)
        if chunk_conflicts:
            savepoint.rollback()
            if not _settle_bulk_chunk(
                db,
                operation_id=operation.id,
                chunk_id=chunk.id,
                owner=actor_id,
                fence=fence,
                status=AttendanceBulkChunkStatus.CONFLICT,
                conflicts=chunk_conflicts,
            ):
                db.rollback()
                return None
        else:
            savepoint.commit()
            if not _settle_bulk_chunk(
                db,
                operation_id=operation.id,
                chunk_id=chunk.id,
                owner=actor_id,
                fence=fence,
                status=AttendanceBulkChunkStatus.APPLIED,
                conflicts=[],
            ):
                db.rollback()
                return None
        db.commit()
        return chunk_conflicts
    except Exception:
        savepoint.rollback()
        db.rollback()
        raise


def _bulk_conflicts(db: Session, operation_id: str) -> list[str]:
    conflicts: list[str] = []
    chunks = db.exec(
        select(AttendanceBulkChunk).where(
            AttendanceBulkChunk.operation_id == operation_id,
            AttendanceBulkChunk.status == AttendanceBulkChunkStatus.CONFLICT,
        )
    ).all()
    for chunk in chunks:
        conflicts.extend(json.loads(chunk.outcome_json or "{}").get("conflicts", []))
    return conflicts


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
