"""Decision 022 import, matching, reconciliation and publication services."""

from __future__ import annotations

import csv
import difflib
import hashlib
import io
import json
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException
from sqlalchemy import text
from sqlmodel import Session, select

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
    TemporaryCardTransition,
    TemporaryCardTransitionCommand,
    TemporaryCardTransitionType,
)
from app.models.centre import Centre
from app.services import audit_service

MATCH_ALGORITHM_VERSION = "plan07-candidates-v1"
TEMPORARY_ASSIGNMENT_TTL = timedelta(hours=24)
TEMPORARY_OPERATION_TTL = timedelta(hours=24)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, default=str, separators=(",", ":"))


def _hash(value: Any) -> str:
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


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
            "SELECT sd.id, m.first_name, m.last_name, m.mobile, m.email "
            "FROM sevadar sd JOIN sangat m ON m.id = sd.sangat_id "
            "WHERE m.centre_id = :centre_id AND sd.status = 'ACTIVE' "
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
    value: str, *, row_number: int, label: str
) -> tuple[datetime | None, str | None]:
    if not value:
        return None, None
    formats = ("%d/%m/%Y %H:%M", "%d/%m/%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S")
    for date_format in formats:
        try:
            return datetime.strptime(value, date_format), None
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")), None
    except ValueError:
        return None, f"invalid_{label}_time_row_{row_number}"


def parse_attendance_csv(raw_csv: bytes) -> list[AttendanceImportRow]:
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
            values["event_time"], row_number=row_number, label="checkin"
        )
        event_end_time, end_warning = _parse_csv_datetime(
            values["event_end_time"], row_number=row_number, label="checkout"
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
            purge_after=utc_now() + timedelta(days=365),
            created_by=actor_id,
            updated_by=actor_id,
        )
        db.add(record)
        db.flush()
        candidates = _write_candidates(db, record)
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
    try:
        rows = parse_attendance_csv(raw_csv)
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
    existing = db.exec(
        select(AttendanceReconciliationDecision).where(
            AttendanceReconciliationDecision.decision_key == _hash(body.idempotency_key)
        )
    ).first()
    if existing is not None:
        if existing.intake_record_id != record_id:
            raise HTTPException(status_code=409, detail="Decision key belongs to another record")
        return existing
    if record.row_version != body.expected_row_version:
        raise HTTPException(status_code=409, detail="Intake record changed; refresh review")
    if record.state in {
        IntakeRecordState.PUBLISHED,
        IntakeRecordState.SUPERSEDED,
        IntakeRecordState.WITHDRAWN,
    }:
        raise HTTPException(status_code=409, detail="Intake record is terminal")
    if (
        body.decision
        in {
            ReconciliationDecisionType.NOT_A_MATCH,
            ReconciliationDecisionType.NEEDS_INFORMATION,
            ReconciliationDecisionType.REJECTED,
        }
        and not (body.reason or "").strip()
    ):
        raise HTTPException(status_code=422, detail="A reason is required for this decision")
    target_id = body.target_id
    if body.decision in {
        ReconciliationDecisionType.MATCHED,
        ReconciliationDecisionType.TEMPORARY_SUBJECT,
    }:
        if body.target_kind is None:
            raise HTTPException(status_code=422, detail="target_kind is required")
        if target_id is None and body.decision == ReconciliationDecisionType.TEMPORARY_SUBJECT:
            subject = TemporaryAttendanceSubject(
                centre_id=record.centre_id,
                first_name=record.raw_first_name,
                last_name=record.raw_last_name,
                mobile=record.raw_mobile,
                email=record.raw_email,
                source_reference=f"{record.batch_id}:{record.source_row_reference}",
                collected_at=record.event_time or utc_now(),
                review_due_at=utc_now() + timedelta(days=365),
                created_by=actor_id,
                updated_by=actor_id,
            )
            db.add(subject)
            db.flush()
            target_id = subject.id
        _assert_target(db, record.centre_id, body.target_kind, target_id)
    decision_key = _hash(body.idempotency_key)
    next_state = {
        ReconciliationDecisionType.MATCHED: IntakeRecordState.MATCHED,
        ReconciliationDecisionType.TEMPORARY_SUBJECT: IntakeRecordState.TEMPORARY_SUBJECT,
        ReconciliationDecisionType.NEEDS_INFORMATION: IntakeRecordState.NEEDS_INFORMATION,
        ReconciliationDecisionType.NOT_A_MATCH: IntakeRecordState.NOT_A_MATCH,
        ReconciliationDecisionType.REJECTED: IntakeRecordState.REJECTED,
        ReconciliationDecisionType.UNDO: IntakeRecordState.SUGGESTIONS_READY,
    }[body.decision]
    decision = AttendanceReconciliationDecision(
        intake_record_id=record.id,
        decision=body.decision,
        target_kind=body.target_kind,
        target_id=target_id,
        expected_row_version=record.row_version,
        row_version_after=record.row_version + 1,
        decision_key=decision_key,
        reason=body.reason,
        previous_decision_id=record.current_decision_id,
        evidence_snapshot_json=_json(_candidate_snapshot(db, record.id)),
        actor_user_id=actor_id,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(decision)
    db.flush()
    record.state = next_state
    record.row_version += 1
    record.current_decision_id = decision.id
    record.updated_by = actor_id
    db.add(record)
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
    if commit:
        db.commit()
        db.refresh(decision)
    return decision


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
    record = db.get(AttendanceIntakeRecord, record_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Intake record not found")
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
    duplicate = db.exec(
        select(AttendanceSubjectLink)
        .join(
            AttendanceIntakeRecord,
            AttendanceIntakeRecord.id == AttendanceSubjectLink.intake_record_id,
        )
        .where(AttendanceIntakeRecord.logical_event_key == record.logical_event_key)
    ).first()
    if duplicate is not None:
        return {"record_id": record_id, "attendance_id": duplicate.attendance_id, "replayed": True}
    event_time = record.event_time or utc_now().replace(tzinfo=None)
    if event_time.tzinfo is not None:
        event_time = as_utc(event_time).replace(tzinfo=None)
    local_day = (
        event_time.replace(tzinfo=UTC).astimezone(centre_timezone(db, record.centre_id)).date()
    )
    if decision.target_kind is AttendanceSubjectKind.PERMANENT:
        attendance = SevadarAttendance(
            sevadar_id=decision.target_id,
            centre_id=record.centre_id,
            event_time=event_time,
            start_time=event_time,
            event_end_time=record.event_end_time,
            business_day=local_day,
            source=AttendanceSource.IMPORT,
            capture_method=AttendanceCaptureMethod.IMPORT,
            provenance_confidence=AttendanceProvenanceConfidence.LIKELY,
            recorded_at=utc_now(),
            import_batch_id=record.batch_id,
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
            event_end_time=record.event_end_time,
            business_day=local_day,
            source=AttendanceSource.IMPORT,
            capture_method=AttendanceCaptureMethod.IMPORT,
            provenance_confidence=AttendanceProvenanceConfidence.LIKELY,
            recorded_at=utc_now(),
            import_batch_id=record.batch_id,
            source_row_reference=record.source_row_reference,
            logical_event_key=record.logical_event_key,
            created_by=actor_id,
            updated_by=actor_id,
        )
    db.add(attendance)
    db.flush()
    link = AttendanceSubjectLink(
        intake_record_id=record.id,
        attendance_id=attendance.id,
        subject_kind=decision.target_kind,
        subject_id=decision.target_id,
        source_decision_id=decision.id,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(link)
    record.state = IntakeRecordState.PUBLISHED
    record.updated_by = actor_id
    db.add(record)
    audit_service.record_audit(
        db,
        entity_type="attendance_import_record",
        entity_id=record.id,
        action="attendance.import.publish",
        actor_id=actor_id,
        centre_id=record.centre_id,
        field="state",
        old_value=IntakeRecordState.MATCHED.value,
        new_value=IntakeRecordState.PUBLISHED.value,
    )
    db.commit()
    return {"record_id": record.id, "attendance_id": attendance.id, "replayed": False}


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
    _assert_target(db, body.centre_id, body.target_kind, body.target_id)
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
    db.flush()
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
    if operation.expires_at <= utc_now():
        operation.status = AttendanceBulkOperationStatus.EXPIRED
        db.commit()
        raise HTTPException(status_code=409, detail="Bulk preview expired")
    snapshot = json.loads(operation.selection_json)
    target_kind = AttendanceSubjectKind(snapshot["target_kind"])
    conflicts: list[str] = []
    operation.status = AttendanceBulkOperationStatus.RUNNING
    operation.updated_by = actor_id
    db.add(operation)
    db.commit()
    chunks = db.exec(
        select(AttendanceBulkChunk)
        .where(
            AttendanceBulkChunk.operation_id == operation.id,
            AttendanceBulkChunk.status == AttendanceBulkChunkStatus.PENDING,
        )
        .order_by(AttendanceBulkChunk.chunk_number)
    ).all()
    for chunk in chunks:
        chunk.status = AttendanceBulkChunkStatus.LEASED
        chunk.lease_owner = actor_id
        chunk.lease_expires_at = utc_now() + timedelta(minutes=10)
        db.add(chunk)
        db.commit()
        chunk_conflicts: list[str] = []
        for record_id in json.loads(chunk.row_ids_json):
            record = db.get(AttendanceIntakeRecord, record_id)
            if record is None or record.row_version != snapshot["versions"].get(record_id):
                chunk_conflicts.append(record_id)
                continue
            try:
                decide_record(
                    db,
                    record_id=record_id,
                    body=AttendanceDecisionCommand(
                        expected_row_version=record.row_version,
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
        chunk.status = (
            AttendanceBulkChunkStatus.CONFLICT
            if chunk_conflicts
            else AttendanceBulkChunkStatus.APPLIED
        )
        chunk.outcome_json = _json({"conflicts": chunk_conflicts})
        db.add(chunk)
        db.commit()
        conflicts.extend(chunk_conflicts)
    operation.status = (
        AttendanceBulkOperationStatus.COMPLETED_WITH_CONFLICTS
        if conflicts
        else AttendanceBulkOperationStatus.COMPLETED
    )
    operation.result_json = _json({"conflicts": conflicts})
    operation.updated_by = actor_id
    db.add(operation)
    audit_service.record_audit(
        db,
        entity_type="attendance_bulk_operation",
        entity_id=operation.id,
        action="attendance.bulk.apply",
        actor_id=actor_id,
        centre_id=operation.centre_id,
        field="status",
        old_value=AttendanceBulkOperationStatus.RUNNING.value,
        new_value=operation.status.value,
    )
    db.commit()
    db.refresh(operation)
    return operation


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
    previous = db.exec(
        select(TemporaryCardTransition).where(
            TemporaryCardTransition.assignment_id == assignment_id,
            TemporaryCardTransition.operation_key_digest == key_digest,
        )
    ).first()
    if previous is not None:
        return json.loads(previous.result_json)
    if assignment.status != TemporaryCardStatus.ASSIGNED.value:
        raise HTTPException(status_code=409, detail="Temporary card assignment is terminal")
    now = utc_now()
    if assignment.expires_at is not None and assignment.expires_at <= now:
        assignment.status = TemporaryCardStatus.EXPIRED.value
        assignment.assigned_to = now
        assignment.revision += 1
        db.add(assignment)
        db.commit()
        raise HTTPException(status_code=409, detail="Temporary card assignment has expired")
    target_status = {
        TemporaryCardTransitionType.RETURN: TemporaryCardStatus.RETURNED.value,
        TemporaryCardTransitionType.REVOKE: TemporaryCardStatus.REVOKED.value,
        TemporaryCardTransitionType.EXPIRE: TemporaryCardStatus.EXPIRED.value,
    }[body.transition]
    assignment.status = target_status
    assignment.assigned_to = now
    assignment.revision += 1
    result = {"assignment_id": assignment.id, "status": target_status, "replayed": False}
    db.add(assignment)
    db.add(
        TemporaryCardTransition(
            assignment_id=assignment.id,
            transition=body.transition,
            from_status=TemporaryCardStatus.ASSIGNED.value,
            to_status=target_status,
            operation_key_digest=key_digest,
            payload_hash=_hash(body.model_dump(mode="json")),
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
    purged = 0
    records = db.exec(
        select(AttendanceIntakeRecord).where(
            AttendanceIntakeRecord.purge_after <= cutoff,
            AttendanceIntakeRecord.purged_at.is_(None),
            AttendanceIntakeRecord.state != IntakeRecordState.PUBLISHED,
        )
    ).all()
    for record in records:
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
        record.validation_warnings_json = _json(["raw_values_purged"])
        record.purged_at = cutoff
        db.add(record)
        purged += 1
    db.commit()
    return purged
