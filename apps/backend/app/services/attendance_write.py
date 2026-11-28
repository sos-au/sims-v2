"""Write one attendance row after the checks a direct save needs.

The manual record route and the approval of a queued entry both call
``insert_manual_attendance``. Permission checks stay with the callers.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from app.core.time import utc_now
from app.models.attendance import (
    AttendanceCaptureMethod,
    AttendanceProvenanceConfidence,
    AttendanceSource,
    SevadarAttendance,
)
from app.services import audit_service
from app.services.check_in_policy import assert_check_in_allowed

ALREADY_CHECKED_IN = "Already checked in — check out first"


@dataclass(frozen=True)
class ManualAttendanceValues:
    """Times in UTC and the centre-local business day of one entry."""

    start_time: datetime
    end_time: datetime | None
    event_time: datetime
    event_end_time: datetime | None
    business_day: date
    scheduled_time: datetime | None = None
    seva_area_id: str | None = None


def get_sevadar_status(db: Session, sevadar_id: str, *, lock: bool = False) -> str | None:
    """Return the current sevadar status, taking the SQLite write lock when requested."""
    dialect = db.get_bind().dialect.name
    if lock and dialect == "sqlite":
        db.execute(
            text("UPDATE sevadar SET updated_at = updated_at WHERE id = :sid"),
            {"sid": sevadar_id},
        )
    lock_clause = " FOR UPDATE" if lock and dialect != "sqlite" else ""
    row = db.execute(
        text("SELECT status FROM sevadar WHERE id = :sid" + lock_clause),
        {"sid": sevadar_id},
    ).first()
    return row.status if row is not None else None


def lock_active_sevadar(db: Session, sevadar_id: str) -> None:
    """Serialise attendance writes and reject inactive subjects."""
    sevadar_status = get_sevadar_status(db, sevadar_id, lock=True)
    if sevadar_status is None:
        raise HTTPException(status_code=404, detail="Sevadar not found")
    if sevadar_status != "Active":
        raise HTTPException(
            status_code=409,
            detail=(
                f"Sevadar status is {sevadar_status}. Attendance can only be recorded "
                "for an Active sevadar."
            ),
            headers={"Cache-Control": "no-store"},
        )


def open_session(
    db: Session, *, sevadar_id: str, business_day: date, exclude_id: str | None = None
) -> Any:
    """The sevadar's open live session on ``business_day``, if one exists.

    Imported v1 rows are history and never count as an open check-in.
    """
    return db.execute(
        text(
            "SELECT id, card_reference FROM sevadar_attendance WHERE sevadar_id = :sid "
            "AND deleted_at IS NULL AND end_time IS NULL AND source <> :legacy "
            "AND business_day = :business_day AND id IS NOT :exclude_id LIMIT 1"
        ),
        {
            "sid": sevadar_id,
            "exclude_id": exclude_id,
            "business_day": business_day,
            "legacy": AttendanceSource.LEGACY.value,
        },
    ).first()


def already_checked_in() -> HTTPException:
    return HTTPException(status_code=409, detail=ALREADY_CHECKED_IN)


def _new_row(
    *,
    centre_id: str,
    sevadar_id: str,
    values: ManualAttendanceValues,
    source: AttendanceSource,
    card_reference: str | None,
    manual_reason: str | None,
    created_by: str,
    back_dated: bool,
) -> SevadarAttendance:
    return SevadarAttendance(
        sevadar_id=sevadar_id,
        centre_id=centre_id,
        seva_area_id=values.seva_area_id,
        scheduled_time=values.scheduled_time,
        start_time=values.start_time,
        end_time=values.end_time,
        source=source,
        capture_method=(
            AttendanceCaptureMethod.CARD_SCAN
            if source == AttendanceSource.QR
            else AttendanceCaptureMethod.MANUAL_ENTRY
        ),
        provenance_confidence=AttendanceProvenanceConfidence.CONFIRMED,
        recorded_at=utc_now(),
        event_time=values.event_time,
        event_end_time=values.event_end_time,
        business_day=values.business_day,
        card_reference=card_reference,
        manual_reason=manual_reason,
        created_by=created_by,
        back_dated=back_dated,
    )


def _add_row(db: Session, row: SevadarAttendance) -> Any:
    """Insert ``row`` in a savepoint; return the open session that won a race, if any."""
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
    except IntegrityError:
        raced = open_session(db, sevadar_id=row.sevadar_id, business_day=row.business_day)
        if raced is None:
            raise
        return raced
    return None


def _audit_record(
    db: Session, row: SevadarAttendance, *, start_time: datetime, actor_id: str, reason: str | None
) -> None:
    audit_service.record_registered(
        db,
        action="attendance.record",
        entity_type="sevadar_attendance",
        entity_id=row.id,
        actor_id=actor_id,
        centre_id=row.centre_id,
        field="start_time",
        old_value=None,
        new_value=start_time,
        reason=reason,
    )


def insert_manual_attendance(
    db: Session,
    *,
    centre_id: str,
    sevadar_id: str,
    values: ManualAttendanceValues,
    created_by: str,
    actor_id: str,
    manual_reason: str | None,
    back_dated: bool,
) -> SevadarAttendance:
    """Run the direct-save checks, then insert and audit one manual row. Does not commit.

    ``created_by`` entered the record; ``actor_id`` is the audit actor, which is
    the approver when a queued entry is approved.
    """
    assert_check_in_allowed(
        db, centre_id=centre_id, sevadar_id=sevadar_id, include_active_seva=False
    )
    lock_active_sevadar(db, sevadar_id)
    if open_session(db, sevadar_id=sevadar_id, business_day=values.business_day) is not None:
        raise already_checked_in()
    row = _new_row(
        centre_id=centre_id,
        sevadar_id=sevadar_id,
        values=values,
        source=AttendanceSource.MANUAL,
        card_reference=None,
        manual_reason=manual_reason,
        created_by=created_by,
        back_dated=back_dated,
    )
    if _add_row(db, row) is not None:
        raise already_checked_in()
    _audit_record(db, row, start_time=values.start_time, actor_id=actor_id, reason=manual_reason)
    return row


def _same_card_session(open_row: Any, card_reference: str) -> str:
    # A closed session may start another cycle on the same day by design; an
    # open one is only a replay when the same card started it.
    if open_row.card_reference != card_reference:
        raise already_checked_in()
    return open_row.id


def insert_qr_attendance(
    db: Session,
    *,
    centre_id: str,
    sevadar_id: str,
    values: ManualAttendanceValues,
    card_reference: str,
    actor_id: str,
) -> str:
    """Insert one QR row, or return the session this card already opened. Does not commit.

    The caller has already checked the check-in rules and locked the sevadar.
    """
    open_row = open_session(db, sevadar_id=sevadar_id, business_day=values.business_day)
    if open_row is not None:
        return _same_card_session(open_row, card_reference)
    row = _new_row(
        centre_id=centre_id,
        sevadar_id=sevadar_id,
        values=values,
        source=AttendanceSource.QR,
        card_reference=card_reference,
        manual_reason=None,
        created_by=actor_id,
        back_dated=False,
    )
    raced = _add_row(db, row)
    if raced is not None:
        return _same_card_session(raced, card_reference)
    _audit_record(db, row, start_time=values.start_time, actor_id=actor_id, reason=None)
    return row.id
