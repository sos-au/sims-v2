"""Temporary attendance subject lifecycle — Decision 022 minimal gate slice."""

from __future__ import annotations

import hashlib
import json
import secrets
from base64 import urlsafe_b64encode
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from cryptography.fernet import Fernet
from fastapi import HTTPException, status
from sqlmodel import Session, select

from app.core.config import settings
from app.core.time import as_utc, centre_timezone, utc_now
from app.models.attendance import (
    AttendanceCaptureMethod,
    AttendanceProvenanceConfidence,
    AttendanceSource,
)
from app.models.attendance_intake import (
    TemporaryAttendanceSubject,
    TemporaryCardAssignment,
    TemporaryCardIssueRequest,
    TemporaryCardIssueResponse,
    TemporaryCardStatus,
    TemporarySubjectAttendance,
    TemporarySubjectCreate,
    TemporarySubjectListResponse,
    TemporarySubjectRecord,
    TemporarySubjectStatus,
)
from app.models.attendance_reconciliation import TemporaryCardOperation
from app.models.centre import Centre
from app.services import audit_service

TEMPORARY_CARD_TTL = timedelta(hours=24)


def _display_code() -> str:
    return f"T{secrets.token_hex(3).upper()}"


def _bearer_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _operation_cipher() -> Fernet:
    key = urlsafe_b64encode(hashlib.sha256(settings.SECRET_KEY.encode("utf-8")).digest())
    return Fernet(key)


def _encrypt_operation_token(token: str) -> str:
    return _operation_cipher().encrypt(token.encode("utf-8")).decode("ascii")


def _decrypt_operation_token(ciphertext: str) -> str:
    return _operation_cipher().decrypt(ciphertext.encode("ascii")).decode("utf-8")


def _to_record(
    db: Session,
    row: TemporaryAttendanceSubject,
    *,
    active_card: TemporaryCardAssignment | None = None,
) -> TemporarySubjectRecord:
    centre = db.get(Centre, row.centre_id)
    return TemporarySubjectRecord(
        id=row.id,
        centre_id=row.centre_id,
        centre_name=centre.name if centre else None,
        first_name=row.first_name,
        last_name=row.last_name,
        mobile=row.mobile,
        email=row.email,
        status=TemporarySubjectStatus(row.status),
        collected_at=row.collected_at,
        notes=row.notes,
        active_card_code=active_card.display_code if active_card else None,
        active_card_assignment_id=active_card.id if active_card else None,
    )


def _active_card(db: Session, subject_id: str) -> TemporaryCardAssignment | None:
    row = db.exec(
        select(TemporaryCardAssignment)
        .where(
            TemporaryCardAssignment.temporary_subject_id == subject_id,
            TemporaryCardAssignment.status == TemporaryCardStatus.ASSIGNED.value,
        )
        .order_by(TemporaryCardAssignment.assigned_from.desc())
    ).first()
    return row


def list_temporary_subjects(db: Session, *, centre_id: str) -> TemporarySubjectListResponse:
    rows = db.exec(
        select(TemporaryAttendanceSubject)
        .where(TemporaryAttendanceSubject.centre_id == centre_id)
        .order_by(TemporaryAttendanceSubject.collected_at.desc())
    ).all()
    items = [_to_record(db, row, active_card=_active_card(db, row.id)) for row in rows]
    return TemporarySubjectListResponse(items=items)


def create_temporary_subject(
    db: Session,
    *,
    body: TemporarySubjectCreate,
    actor_id: str,
) -> TemporarySubjectRecord:
    if db.get(Centre, body.centre_id) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="centre_id not found"
        )
    row = TemporaryAttendanceSubject(
        centre_id=body.centre_id,
        first_name=body.first_name,
        last_name=body.last_name,
        mobile=body.mobile,
        email=body.email,
        notes=body.notes,
        status=TemporarySubjectStatus.ACTIVE.value,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(row)
    db.flush()
    audit_service.record_registered(
        db,
        action="temp.subject.create",
        entity_type="temporary_attendance_subject",
        entity_id=row.id,
        actor_id=actor_id,
        centre_id=body.centre_id,
        field="status",
        old_value=None,
        new_value=TemporarySubjectStatus.ACTIVE.value,
    )
    db.commit()
    db.refresh(row)
    return _to_record(db, row)


def _event_values(value: datetime | None, tz: ZoneInfo) -> tuple[datetime, date]:
    source = datetime.now(tz) if value is None else value
    if source.tzinfo is not None:
        utc = as_utc(source).replace(tzinfo=None)
    else:
        utc = source
    local = utc.replace(tzinfo=UTC).astimezone(tz)
    return utc, local.date()


def issue_temporary_card(
    db: Session,
    *,
    subject_id: str,
    body: TemporaryCardIssueRequest,
    actor_id: str,
) -> TemporaryCardIssueResponse:
    operation_key = body.idempotency_key
    operation_digest = _bearer_digest(operation_key) if operation_key else None
    payload_hash = _bearer_digest(
        json.dumps(
            {"subject_id": subject_id, "centre_id": body.centre_id, "check_in": body.check_in},
            sort_keys=True,
        )
    )
    if operation_digest is not None:
        operation = db.exec(
            select(TemporaryCardOperation).where(
                TemporaryCardOperation.centre_id == body.centre_id,
                TemporaryCardOperation.operation_kind == "ISSUE",
                TemporaryCardOperation.idempotency_key_digest == operation_digest,
            )
        ).first()
        if operation is not None:
            if operation.expires_at <= utc_now():
                raise HTTPException(status_code=409, detail="Card issue receipt has expired")
            if operation.payload_hash != payload_hash:
                raise HTTPException(status_code=409, detail="Card idempotency payload changed")
            result = json.loads(operation.result_json)
            assignment = db.get(TemporaryCardAssignment, result["assignment_id"])
            subject = db.get(TemporaryAttendanceSubject, subject_id)
            if assignment is None or subject is None:
                raise HTTPException(status_code=409, detail="Card issue receipt is incomplete")
            return TemporaryCardIssueResponse(
                subject=_to_record(db, subject, active_card=assignment),
                display_code=result["display_code"],
                bearer_token=_decrypt_operation_token(result["bearer_token_ciphertext"]),
                attendance_id=result.get("attendance_id"),
                assignment_id=assignment.id,
                replayed=True,
            )
    subject = db.get(TemporaryAttendanceSubject, subject_id)
    if subject is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found")
    if subject.centre_id != body.centre_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Centre mismatch")
    if subject.status != TemporarySubjectStatus.ACTIVE.value:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Subject is not active")

    existing = db.exec(
        select(TemporaryCardAssignment).where(
            TemporaryCardAssignment.temporary_subject_id == subject_id,
            TemporaryCardAssignment.status == TemporaryCardStatus.ASSIGNED.value,
        )
    ).first()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Subject already has an active temporary card assignment",
        )

    display = _display_code()
    bearer = secrets.token_urlsafe(32)
    now = utc_now()
    if now.tzinfo is not None:
        now = now.replace(tzinfo=None)
    assignment = TemporaryCardAssignment(
        centre_id=body.centre_id,
        temporary_subject_id=subject_id,
        display_code=display,
        bearer_digest=_bearer_digest(bearer),
        status=TemporaryCardStatus.ASSIGNED.value,
        assigned_from=now,
        expires_at=now + TEMPORARY_CARD_TTL,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(assignment)
    db.flush()

    attendance_id: str | None = None
    if body.check_in:
        tz = centre_timezone(db, body.centre_id)
        event_time, business_day = _event_values(None, tz)
        attendance = TemporarySubjectAttendance(
            temporary_subject_id=subject_id,
            centre_id=body.centre_id,
            start_time=event_time,
            event_time=event_time,
            business_day=business_day,
            source=AttendanceSource.QR,
            capture_method=AttendanceCaptureMethod.CARD_SCAN,
            provenance_confidence=AttendanceProvenanceConfidence.CONFIRMED,
            card_reference=display,
            created_by=actor_id,
            updated_by=actor_id,
        )
        db.add(attendance)
        db.flush()
        attendance_id = attendance.id

    audit_service.record_registered(
        db,
        action="temp.card.issue",
        entity_type="temporary_card_assignment",
        entity_id=assignment.id,
        actor_id=actor_id,
        centre_id=body.centre_id,
        field="display_code",
        old_value=None,
        new_value=display,
    )
    if operation_digest is not None:
        db.add(
            TemporaryCardOperation(
                centre_id=body.centre_id,
                operation_kind="ISSUE",
                idempotency_key_digest=operation_digest,
                payload_hash=payload_hash,
                result_json=json.dumps(
                    {
                        "assignment_id": assignment.id,
                        "display_code": display,
                        "bearer_token_ciphertext": _encrypt_operation_token(bearer),
                        "attendance_id": attendance_id,
                    },
                    sort_keys=True,
                ),
                expires_at=now + TEMPORARY_CARD_TTL,
                created_by=actor_id,
                updated_by=actor_id,
            )
        )
    db.commit()
    db.refresh(subject)
    return TemporaryCardIssueResponse(
        subject=_to_record(db, subject, active_card=assignment),
        display_code=display,
        bearer_token=bearer,
        attendance_id=attendance_id,
        assignment_id=assignment.id,
    )


def resolve_temporary_bearer(
    db: Session,
    *,
    bearer_token: str,
    centre_id: str,
) -> TemporarySubjectRecord:
    digest = _bearer_digest(bearer_token)
    row = db.exec(
        select(TemporaryCardAssignment).where(
            TemporaryCardAssignment.bearer_digest == digest,
            TemporaryCardAssignment.centre_id == centre_id,
            TemporaryCardAssignment.status == TemporaryCardStatus.ASSIGNED.value,
        )
    ).first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Temporary card not found",
        )
    subject = db.get(TemporaryAttendanceSubject, row.temporary_subject_id)
    if subject is None or subject.status != TemporarySubjectStatus.ACTIVE.value:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Subject is not active")
    return _to_record(db, subject, active_card=row)


def check_in_temporary_subject(
    db: Session,
    *,
    subject_id: str,
    centre_id: str,
    actor_id: str,
    card_reference: str | None = None,
) -> str:
    subject = db.get(TemporaryAttendanceSubject, subject_id)
    if subject is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found")
    if subject.centre_id != centre_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Centre mismatch")
    if subject.status != TemporarySubjectStatus.ACTIVE.value:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Subject is not active")

    tz = centre_timezone(db, centre_id)
    event_time, business_day = _event_values(None, tz)
    open_row = db.exec(
        select(TemporarySubjectAttendance).where(
            TemporarySubjectAttendance.temporary_subject_id == subject_id,
            TemporarySubjectAttendance.deleted_at.is_(None),
            TemporarySubjectAttendance.business_day == business_day,
            TemporarySubjectAttendance.event_end_time.is_(None),
        )
    ).first()
    if open_row is not None:
        return open_row.id

    attendance = TemporarySubjectAttendance(
        temporary_subject_id=subject_id,
        centre_id=centre_id,
        start_time=event_time,
        event_time=event_time,
        business_day=business_day,
        source=AttendanceSource.MANUAL if card_reference is None else AttendanceSource.QR,
        capture_method=(
            AttendanceCaptureMethod.MANUAL_ENTRY
            if card_reference is None
            else AttendanceCaptureMethod.CARD_SCAN
        ),
        provenance_confidence=AttendanceProvenanceConfidence.CONFIRMED,
        card_reference=card_reference,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(attendance)
    db.flush()
    audit_service.record_registered(
        db,
        action="temp.attendance.check_in",
        entity_type="temporary_subject_attendance",
        entity_id=attendance.id,
        actor_id=actor_id,
        centre_id=centre_id,
        field="temporary_subject_id",
        old_value=None,
        new_value=subject_id,
    )
    db.commit()
    return attendance.id
