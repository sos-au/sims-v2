"""Temporary attendance subject lifecycle — Decision 022 minimal gate slice."""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlmodel import Session, select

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
from app.models.centre import Centre
from app.services import audit_service


def _display_code() -> str:
    return f"T{secrets.token_hex(3).upper()}"


def _bearer_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _to_record(
    db: Session, row: TemporaryAttendanceSubject, *, active_card: str | None = None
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
        active_card_code=active_card,
    )


def _active_card_code(db: Session, subject_id: str) -> str | None:
    row = db.exec(
        select(TemporaryCardAssignment)
        .where(
            TemporaryCardAssignment.temporary_subject_id == subject_id,
            TemporaryCardAssignment.status == TemporaryCardStatus.ASSIGNED.value,
        )
        .order_by(TemporaryCardAssignment.assigned_from.desc())
    ).first()
    return row.display_code if row else None


def list_temporary_subjects(db: Session, *, centre_id: str) -> TemporarySubjectListResponse:
    rows = db.exec(
        select(TemporaryAttendanceSubject)
        .where(TemporaryAttendanceSubject.centre_id == centre_id)
        .order_by(TemporaryAttendanceSubject.collected_at.desc())
    ).all()
    items = [_to_record(db, row, active_card=_active_card_code(db, row.id)) for row in rows]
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
    db.commit()
    db.refresh(subject)
    return TemporaryCardIssueResponse(
        subject=_to_record(db, subject, active_card=display),
        display_code=display,
        bearer_token=bearer,
        attendance_id=attendance_id,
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
    return _to_record(db, subject, active_card=row.display_code)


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
