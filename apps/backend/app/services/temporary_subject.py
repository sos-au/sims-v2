"""Temporary attendance subject lifecycle — Decision 022 minimal gate slice."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from base64 import urlsafe_b64encode
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from cryptography.fernet import Fernet
from fastapi import HTTPException, status
from sqlalchemy import or_, update
from sqlalchemy.exc import IntegrityError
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
from app.models.seva_area import Event
from app.services import audit_service

TEMPORARY_CARD_TTL = timedelta(hours=24)
TEMPORARY_SUBJECT_MAX_RETENTION = timedelta(days=730)


def _review_deadline(subject: TemporaryAttendanceSubject, now: datetime) -> datetime:
    collected_at = as_utc(subject.collected_at)
    return min(collected_at + TEMPORARY_SUBJECT_MAX_RETENTION, now + timedelta(days=365))


def _display_code() -> str:
    return f"T{secrets.token_hex(3).upper()}"


def _bearer_digest(token: str) -> str:
    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"), token.encode("utf-8"), hashlib.sha256
    ).hexdigest()


def _legacy_bearer_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _operation_cipher() -> Fernet:
    key = urlsafe_b64encode(hashlib.sha256(settings.SECRET_KEY.encode("utf-8")).digest())
    return Fernet(key)


def _encrypt_operation_token(token: str) -> str:
    return _operation_cipher().encrypt(token.encode("utf-8")).decode("ascii")


def _decrypt_operation_token(ciphertext: str) -> str:
    return _operation_cipher().decrypt(ciphertext.encode("ascii")).decode("utf-8")


def _replay_issue_operation(
    db: Session,
    *,
    operation: TemporaryCardOperation,
    subject: TemporaryAttendanceSubject,
    body: TemporaryCardIssueRequest,
    actor_id: str,
    payload_hashes: set[str],
) -> TemporaryCardIssueResponse:
    if operation.created_by != actor_id:
        raise HTTPException(status_code=409, detail="Card issue idempotency key is in use")
    if operation.expires_at <= utc_now():
        operation.result_json = json.dumps({"expired": True}, sort_keys=True)
        db.add(operation)
        db.commit()
        raise HTTPException(status_code=409, detail="Card issue receipt has expired")
    if operation.payload_hash not in payload_hashes:
        raise HTTPException(status_code=409, detail="Card idempotency payload changed")
    result = json.loads(operation.result_json)
    assignment = db.get(TemporaryCardAssignment, result["assignment_id"])
    if (
        assignment is None
        or assignment.status != TemporaryCardStatus.ASSIGNED.value
        or assignment.expires_at is None
        or assignment.expires_at <= utc_now()
        or assignment.event_id != body.event_id
        or assignment.session_key != body.session_key
    ):
        raise HTTPException(status_code=409, detail="Card issue receipt is incomplete")
    return TemporaryCardIssueResponse(
        subject=_to_record(db, subject, active_card=assignment),
        display_code=result["display_code"],
        bearer_token=_decrypt_operation_token(result["bearer_token_ciphertext"]),
        attendance_id=result.get("attendance_id"),
        assignment_id=assignment.id,
        replayed=True,
    )


def _to_record(
    db: Session,
    row: TemporaryAttendanceSubject,
    *,
    active_card: TemporaryCardAssignment | None = None,
    include_sensitive: bool = True,
) -> TemporarySubjectRecord:
    centre = db.get(Centre, row.centre_id)
    return TemporarySubjectRecord(
        id=row.id,
        centre_id=row.centre_id,
        centre_name=centre.name if centre else None,
        first_name=row.first_name if include_sensitive else None,
        last_name=row.last_name if include_sensitive else None,
        mobile=row.mobile if include_sensitive else None,
        email=row.email if include_sensitive else None,
        status=TemporarySubjectStatus(row.status),
        collected_at=row.collected_at,
        notes=row.notes if include_sensitive else None,
        active_card_code=active_card.display_code if active_card else None,
        active_card_assignment_id=active_card.id if active_card else None,
    )


def _active_card(db: Session, subject_id: str) -> TemporaryCardAssignment | None:
    now = utc_now()
    row = db.exec(
        select(TemporaryCardAssignment)
        .where(
            TemporaryCardAssignment.temporary_subject_id == subject_id,
            TemporaryCardAssignment.status == TemporaryCardStatus.ASSIGNED.value,
            TemporaryCardAssignment.expires_at > now,
        )
        .order_by(TemporaryCardAssignment.assigned_from.desc())
    ).first()
    return row


def _validate_event_scope(
    db: Session, *, centre_id: str, event_id: str, not_found: bool = False
) -> None:
    event = db.get(Event, event_id)
    if event is None or event.centre_id != centre_id or not event.is_active:
        raise HTTPException(
            status_code=404 if not_found else 422,
            detail=(
                "Temporary card not found"
                if not_found
                else "Event is outside centre scope or inactive"
            ),
        )


def list_temporary_subjects(
    db: Session, *, centre_id: str, include_sensitive: bool = True
) -> TemporarySubjectListResponse:
    rows = db.exec(
        select(TemporaryAttendanceSubject)
        .where(TemporaryAttendanceSubject.centre_id == centre_id)
        .order_by(TemporaryAttendanceSubject.collected_at.desc())
    ).all()
    items = [
        _to_record(
            db,
            row,
            active_card=_active_card(db, row.id),
            include_sensitive=include_sensitive,
        )
        for row in rows
    ]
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
        source_reference=body.source_reference,
        status=TemporarySubjectStatus.ACTIVE.value,
        review_due_at=utc_now() + timedelta(days=365),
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
    operation_legacy_digest = _legacy_bearer_digest(operation_key) if operation_key else None
    payload = json.dumps(
        {
            "subject_id": subject_id,
            "centre_id": body.centre_id,
            "check_in": body.check_in,
            "event_id": body.event_id,
            "session_key": body.session_key,
        },
        sort_keys=True,
    )
    payload_hash = _bearer_digest(payload)
    legacy_payload_hash = _legacy_bearer_digest(payload)
    legacy_payload = json.dumps(
        {
            "subject_id": subject_id,
            "centre_id": body.centre_id,
            "check_in": body.check_in,
        },
        sort_keys=True,
    )
    legacy_shape_payload_hashes = {
        _bearer_digest(legacy_payload),
        _legacy_bearer_digest(legacy_payload),
    }
    subject = db.exec(
        select(TemporaryAttendanceSubject)
        .where(TemporaryAttendanceSubject.id == subject_id)
        .with_for_update()
    ).first()
    if subject is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found")
    if subject.centre_id != body.centre_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Centre mismatch")
    if subject.status != TemporarySubjectStatus.ACTIVE.value:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Subject is not active")
    if operation_digest is not None:
        operation = db.exec(
            select(TemporaryCardOperation)
            .where(
                TemporaryCardOperation.centre_id == body.centre_id,
                TemporaryCardOperation.operation_kind == "ISSUE",
                TemporaryCardOperation.idempotency_key_digest.in_(
                    (operation_digest, operation_legacy_digest)
                ),
            )
            .with_for_update()
        ).first()
        if operation is not None:
            return _replay_issue_operation(
                db,
                operation=operation,
                subject=subject,
                body=body,
                actor_id=actor_id,
                payload_hashes={
                    payload_hash,
                    legacy_payload_hash,
                    *legacy_shape_payload_hashes,
                },
            )
    _validate_event_scope(db, centre_id=body.centre_id, event_id=body.event_id)
    subject.review_due_at = _review_deadline(subject, utc_now())
    db.add(subject)

    now = utc_now()
    expired_assignments = db.exec(
        select(TemporaryCardAssignment)
        .where(
            TemporaryCardAssignment.temporary_subject_id == subject_id,
            TemporaryCardAssignment.status == TemporaryCardStatus.ASSIGNED.value,
            TemporaryCardAssignment.expires_at <= now,
        )
        .limit(100)
    ).all()
    for expired in expired_assignments:
        expired.status = TemporaryCardStatus.EXPIRED.value
        expired.assigned_to = now
        expired.revision += 1
        expired.updated_by = actor_id
        db.add(expired)
        audit_service.record_registered(
            db,
            action="temp.card.transition",
            entity_type="temporary_card_assignment",
            entity_id=expired.id,
            actor_id=actor_id,
            centre_id=expired.centre_id,
            field="status",
            old_value=TemporaryCardStatus.ASSIGNED.value,
            new_value=TemporaryCardStatus.EXPIRED.value,
        )
    existing = db.exec(
        select(TemporaryCardAssignment).where(
            TemporaryCardAssignment.temporary_subject_id == subject_id,
            TemporaryCardAssignment.status == TemporaryCardStatus.ASSIGNED.value,
            or_(
                TemporaryCardAssignment.expires_at.is_(None),
                TemporaryCardAssignment.expires_at > now,
            ),
        )
    ).first()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Subject already has an active temporary card assignment",
        )

    display = _display_code()
    bearer = secrets.token_urlsafe(32)
    if now.tzinfo is not None:
        now = now.replace(tzinfo=None)
    assignment = TemporaryCardAssignment(
        centre_id=body.centre_id,
        temporary_subject_id=subject_id,
        display_code=display,
        bearer_digest=_bearer_digest(bearer),
        status=TemporaryCardStatus.ASSIGNED.value,
        assigned_from=now,
        event_id=body.event_id,
        session_key=body.session_key,
        bearer_nonce_digest=_bearer_digest(bearer),
        expires_at=now + TEMPORARY_CARD_TTL,
        created_by=actor_id,
        updated_by=actor_id,
    )
    try:
        db.add(assignment)
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        if operation_digest is not None:
            replay = db.exec(
                select(TemporaryCardOperation).where(
                    TemporaryCardOperation.centre_id == body.centre_id,
                    TemporaryCardOperation.operation_kind == "ISSUE",
                    TemporaryCardOperation.idempotency_key_digest.in_(
                        (operation_digest, operation_legacy_digest)
                    ),
                )
            ).first()
            if replay is not None:
                replay_subject = db.get(TemporaryAttendanceSubject, subject_id)
                if replay_subject is not None:
                    return _replay_issue_operation(
                        db,
                        operation=replay,
                        subject=replay_subject,
                        body=body,
                        actor_id=actor_id,
                        payload_hashes={
                            payload_hash,
                            legacy_payload_hash,
                            *legacy_shape_payload_hashes,
                        },
                    )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Subject already has an active temporary card assignment",
        ) from exc

    attendance_id: str | None = None
    if body.check_in:
        tz = centre_timezone(db, body.centre_id)
        event_time, business_day = _event_values(None, tz)
        attendance = TemporarySubjectAttendance(
            temporary_subject_id=subject_id,
            centre_id=body.centre_id,
            start_time=event_time,
            event_time=event_time,
            assignment_id=assignment.id,
            business_day=business_day,
            source=AttendanceSource.QR,
            capture_method=AttendanceCaptureMethod.CARD_SCAN,
            provenance_confidence=AttendanceProvenanceConfidence.CONFIRMED,
            card_reference=display,
            created_by=actor_id,
            updated_by=actor_id,
        )
        db.add(attendance)
        try:
            db.flush()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Temporary subject already has an open attendance session",
            ) from exc
        attendance_id = attendance.id
        assignment.bearer_nonce_digest = None
        assignment.revision += 1
        db.add(assignment)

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
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if operation_digest is not None:
            replay = db.exec(
                select(TemporaryCardOperation).where(
                    TemporaryCardOperation.centre_id == body.centre_id,
                    TemporaryCardOperation.operation_kind == "ISSUE",
                    TemporaryCardOperation.idempotency_key_digest.in_(
                        (operation_digest, operation_legacy_digest)
                    ),
                )
            ).first()
            if replay is not None:
                return _replay_issue_operation(
                    db,
                    operation=replay,
                    subject=subject,
                    body=body,
                    actor_id=actor_id,
                    payload_hashes={
                        payload_hash,
                        legacy_payload_hash,
                        *legacy_shape_payload_hashes,
                    },
                )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Temporary card issue conflicted with another request",
        ) from exc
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
    event_id: str,
    session_key: str,
    include_sensitive: bool = True,
) -> TemporarySubjectRecord:
    _validate_event_scope(db, centre_id=centre_id, event_id=event_id, not_found=True)
    digest = _bearer_digest(bearer_token)
    legacy_digest = _legacy_bearer_digest(bearer_token)
    row = db.exec(
        select(TemporaryCardAssignment).where(
            TemporaryCardAssignment.bearer_digest.in_((digest, legacy_digest)),
            TemporaryCardAssignment.centre_id == centre_id,
            TemporaryCardAssignment.event_id == event_id,
            TemporaryCardAssignment.session_key == session_key,
            TemporaryCardAssignment.bearer_nonce_digest.is_not(None),
            TemporaryCardAssignment.status == TemporaryCardStatus.ASSIGNED.value,
            TemporaryCardAssignment.expires_at > utc_now(),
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
    return _to_record(db, subject, active_card=row, include_sensitive=include_sensitive)


def check_in_temporary_subject(
    db: Session,
    *,
    subject_id: str,
    centre_id: str,
    actor_id: str,
    card_reference: str | None = None,
    bearer_token: str | None = None,
    event_id: str | None = None,
    session_key: str | None = None,
) -> str:
    bearer_assignment: TemporaryCardAssignment | None = None
    subject = db.get(TemporaryAttendanceSubject, subject_id)
    if subject is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found")
    if subject.centre_id != centre_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Centre mismatch")
    if subject.status != TemporarySubjectStatus.ACTIVE.value:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Subject is not active")

    if bearer_token is not None:
        if event_id is None or session_key is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Bearer check-in requires event_id and session_key",
            )
        _validate_event_scope(db, centre_id=centre_id, event_id=event_id)
        digest = _bearer_digest(bearer_token)
        legacy_digest = _legacy_bearer_digest(bearer_token)
        bearer_assignment = db.exec(
            select(TemporaryCardAssignment).where(
                TemporaryCardAssignment.temporary_subject_id == subject_id,
                TemporaryCardAssignment.centre_id == centre_id,
                TemporaryCardAssignment.event_id == event_id,
                TemporaryCardAssignment.session_key == session_key,
                TemporaryCardAssignment.bearer_digest.in_((digest, legacy_digest)),
                TemporaryCardAssignment.status == TemporaryCardStatus.ASSIGNED.value,
                TemporaryCardAssignment.expires_at > utc_now(),
            )
        ).first()
        if bearer_assignment is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Temporary card not found"
            )
        if card_reference is not None and card_reference != bearer_assignment.display_code:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="Card reference mismatch"
            )
        if bearer_assignment.bearer_nonce_digest is None:
            existing = db.exec(
                select(TemporarySubjectAttendance).where(
                    TemporarySubjectAttendance.assignment_id == bearer_assignment.id,
                    TemporarySubjectAttendance.deleted_at.is_(None),
                )
            ).first()
            if existing is not None:
                return existing.id
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Temporary card not found"
            )
    elif card_reference is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Card check-in requires bearer_token",
        )

    tz = centre_timezone(db, centre_id)
    event_time, business_day = _event_values(None, tz)
    open_statement = select(TemporarySubjectAttendance).where(
        TemporarySubjectAttendance.temporary_subject_id == subject_id,
        TemporarySubjectAttendance.deleted_at.is_(None),
        TemporarySubjectAttendance.business_day == business_day,
        TemporarySubjectAttendance.event_end_time.is_(None),
    )
    if bearer_assignment is not None:
        open_statement = open_statement.where(
            TemporarySubjectAttendance.assignment_id == bearer_assignment.id
        )
    open_row = db.exec(open_statement).first()
    if open_row is not None:
        if bearer_token is not None:
            db.commit()
        return open_row.id
    if bearer_assignment is not None:
        other_open = db.exec(
            select(TemporarySubjectAttendance).where(
                TemporarySubjectAttendance.temporary_subject_id == subject_id,
                TemporarySubjectAttendance.deleted_at.is_(None),
                TemporarySubjectAttendance.business_day == business_day,
                TemporarySubjectAttendance.event_end_time.is_(None),
            )
        ).first()
        if other_open is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Temporary subject already has an open attendance session",
            )

    if bearer_token is not None and bearer_assignment is not None:
        changed = db.execute(
            update(TemporaryCardAssignment)
            .where(
                TemporaryCardAssignment.id == bearer_assignment.id,
                TemporaryCardAssignment.bearer_nonce_digest.in_((digest, legacy_digest)),
                TemporaryCardAssignment.status == TemporaryCardStatus.ASSIGNED.value,
                TemporaryCardAssignment.expires_at > utc_now(),
            )
            .values(bearer_nonce_digest=None, revision=TemporaryCardAssignment.revision + 1)
        ).rowcount
        if changed != 1:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Temporary card not found"
            )

    attendance = TemporarySubjectAttendance(
        temporary_subject_id=subject_id,
        centre_id=centre_id,
        start_time=event_time,
        event_time=event_time,
        business_day=business_day,
        source=(
            AttendanceSource.QR
            if card_reference is not None or bearer_assignment is not None
            else AttendanceSource.MANUAL
        ),
        capture_method=(
            AttendanceCaptureMethod.CARD_SCAN
            if card_reference is not None or bearer_assignment is not None
            else AttendanceCaptureMethod.MANUAL_ENTRY
        ),
        provenance_confidence=AttendanceProvenanceConfidence.CONFIRMED,
        card_reference=card_reference
        or (bearer_assignment.display_code if bearer_assignment is not None else None),
        assignment_id=bearer_assignment.id if bearer_assignment is not None else None,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(attendance)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        existing = db.exec(
            select(TemporarySubjectAttendance).where(
                TemporarySubjectAttendance.temporary_subject_id == subject_id,
                TemporarySubjectAttendance.deleted_at.is_(None),
                TemporarySubjectAttendance.business_day == business_day,
                TemporarySubjectAttendance.event_end_time.is_(None),
            )
        ).first()
        if existing is None:
            raise
        return existing.id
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
