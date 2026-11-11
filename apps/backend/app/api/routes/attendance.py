"""Sevadar attendance endpoints.

GET  /sevadars/{id}/attendance  — attendance history (newest first) + summary roll-up
POST /sevadars/{id}/attendance  — record attendance (manual entry or QR check-in)

Attendance is linked to the SEVADAR (not a seva). ``seva_area_id`` is optional
context, only set when a caller explicitly provides one — a check-in records the
person's presence, never an inferred seva.
"""

from __future__ import annotations

import csv
import io
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.api.deps import (
    CurrentAccess,
    CurrentAuthSession,
    CurrentUser,
    SessionDep,
    allowed_centre_ids,
    allowed_centre_ids_for_permission,
    assert_centre_access,
    require_permission,
    require_privileged_permission,
    require_totp_assurance,
)
from app.core.sql import duration_minutes_expr, full_name_expr, month_bucket_expr
from app.core.time import as_utc, centre_timezone, centre_today, utc_now
from app.models.attendance import (
    AreaCount,
    AttendanceCaptureMethod,
    AttendanceCorrectRequest,
    AttendanceCreate,
    AttendanceDashboard,
    AttendanceListResponse,
    AttendanceProvenanceConfidence,
    AttendanceRecord,
    AttendanceSource,
    AttendanceSummary,
    AttendanceTodayStatus,
    AttendanceVoidRequest,
    MonthCount,
    SevadarAttendance,
    SevadarCount,
)
from app.models.base import new_uuid
from app.models.centre import Centre
from app.services import audit_service
from app.services.attendance_register_export import (
    build_attendance_register_export,
    freeze_filter_scope,
    record_export_denied,
)
from app.services.check_in_policy import assert_check_in_allowed
from app.services.display_time import database_today, export_month
from app.services.export_presentation import public_export_headers
from app.services.files import photo_url as _photo_url
from app.services.sevadar_centre import (
    assert_sevadar_may_operate_at,
    sevadar_home_centre_id,
)

router = APIRouter(prefix="/sevadars", tags=["attendance"])


def _sevadar_centre_id(db, sevadar_id: str) -> str | None:
    """Owning (home) centre of a sevadar via their sangat person."""
    return sevadar_home_centre_id(db, sevadar_id)


def _resolve_ops_centre_id(db, sevadar_id: str, requested: str | None) -> str:
    """Resolve attendance centre: explicit request, deployment, then home."""
    home = sevadar_home_centre_id(db, sevadar_id)
    if home is None:
        raise HTTPException(status_code=404, detail="Sevadar not found")
    deployment = db.execute(
        text("SELECT centre_id FROM database_centre WHERE singleton = 1")
    ).scalar()
    ops = requested or deployment or home
    assert_sevadar_may_operate_at(db, sevadar_id=sevadar_id, centre_id=ops)
    return ops


def _open_attendance_row(db: SessionDep, *, sevadar_id: str, business_day: date):
    return db.execute(
        text(
            "SELECT id, centre_id, event_time, end_time, business_day FROM sevadar_attendance "
            "WHERE sevadar_id = :sid AND deleted_at IS NULL "
            "AND business_day = :business_day AND end_time IS NULL "
            "ORDER BY event_time DESC LIMIT 1"
        ),
        {"sid": sevadar_id, "business_day": business_day},
    ).first()


def _resolve_open_attendance(db: SessionDep, *, sevadar_id: str, requested_centre: str | None):
    ops_centre = _resolve_ops_centre_id(db, sevadar_id, requested_centre)
    # The ops centre is only a timezone anchor until the open row is found.
    # The row's centre is authoritative for access and attendance mutations.
    business_day = datetime.now(centre_timezone(db, ops_centre)).date()
    row = _open_attendance_row(
        db,
        sevadar_id=sevadar_id,
        business_day=business_day,
    )
    return row, ops_centre


def get_sevadar_status(db: SessionDep, sevadar_id: str, *, lock: bool = False) -> str | None:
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


def lock_active_sevadar(db: SessionDep, sevadar_id: str) -> None:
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


def _record(row) -> AttendanceRecord:
    event_time = _api_utc(row.event_time or row.start_time)
    event_end_time = _api_utc(row.event_end_time or row.end_time)
    return AttendanceRecord(
        id=row.id,
        sevadar_id=row.sevadar_id,
        seva_area=row.area_name,
        scheduled_time=_api_utc(row.scheduled_time),
        start_time=event_time,
        end_time=event_end_time,
        event_time=event_time,
        event_end_time=event_end_time,
        business_day=row.business_day,
        duration_minutes=int(row.dur) if row.dur is not None else None,
        source=row.source,
        capture_method=row.capture_method,
        provenance_confidence=row.provenance_confidence,
        recorded_at=_api_utc(row.recorded_at),
        card_reference=row.card_reference,
        import_batch_id=row.import_batch_id,
        manual_reason=row.manual_reason,
    )


def _centre_local_time(value: datetime | None, tz: ZoneInfo) -> datetime:
    if value is None:
        return datetime.now(tz).replace(tzinfo=None)
    if value.tzinfo is None:
        return value
    return value.astimezone(tz).replace(tzinfo=None)


def _centre_utc_time(value: datetime, tz: ZoneInfo) -> datetime:
    if value.tzinfo is not None:
        return as_utc(value).replace(tzinfo=None)
    candidates: dict[datetime, datetime] = {}
    for fold in (0, 1):
        local = value.replace(tzinfo=tz, fold=fold)
        utc = local.astimezone(UTC)
        if utc.astimezone(tz).replace(tzinfo=None) == value:
            candidates[utc] = local
    if len(candidates) != 1:
        raise ValueError(
            f"Invalid or ambiguous centre-local timestamp {value.isoformat()} in {tz.key}"
        )
    return next(iter(candidates)).replace(tzinfo=None)


def _api_utc(value: datetime | str | None) -> datetime | None:
    if value is None:
        return None
    parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
    return as_utc(parsed)


def _event_values(value: datetime | None, tz: ZoneInfo) -> tuple[datetime, datetime, date]:
    source = datetime.now(tz) if value is None else value
    utc = _centre_utc_time(source, tz)
    local = utc.replace(tzinfo=UTC).astimezone(tz)
    return utc, utc, local.date()


def _day_bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time.min)
    return start, start + timedelta(days=1)


@router.get(
    "/{sevadar_id}/attendance",
    dependencies=[Depends(require_permission("attendance.read"))],
)
def list_attendance(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    limit: int = Query(default=50, le=200),
    offset: int = Query(default=0),
    date_from: date | None = Query(default=None, alias="from"),
    date_to: date | None = Query(default=None, alias="to"),
) -> AttendanceListResponse:
    """Paginated attendance history + a summary roll-up for one sevadar.

    ``from`` and ``to`` narrow the listed rows and ``total`` by business day,
    inclusive at both ends. The summary stays lifetime: those tiles report
    profile facts, so a range filter must not rewrite them.
    """
    centre = _sevadar_centre_id(db, sevadar_id)
    if centre is None:
        raise HTTPException(status_code=404, detail="Sevadar not found")
    assert_centre_access(access, centre)

    summary_duration = duration_minutes_expr("event_time", "event_end_time", db)
    today = datetime.now(centre_timezone(db, centre)).date()
    year_start = date(today.year, 1, 1)
    next_year = date(today.year + 1, 1, 1)

    srow = db.execute(
        text(
            f"""
            SELECT COUNT(DISTINCT business_day) AS n,
                   COALESCE(SUM({summary_duration}), 0) AS mins,
                   MAX(COALESCE(event_end_time, event_time)) AS last_at,
                   MIN(event_time) AS first_at,
                   COUNT(DISTINCT CASE
                       WHEN business_day >= :year_start AND business_day < :next_year
                       THEN business_day
                   END) AS this_year
            FROM sevadar_attendance
            WHERE sevadar_id = :sid AND deleted_at IS NULL
            """
        ),
        {"sid": sevadar_id, "year_start": year_start, "next_year": next_year},
    ).first()
    lifetime_sessions = int(srow.n or 0)
    summary = AttendanceSummary(
        total_sessions=lifetime_sessions,
        total_hours=round(float(srow.mins or 0) / 60, 1),
        last_attended=_api_utc(srow.last_at),
        first_attended=_api_utc(srow.first_at),
        sessions_this_year=int(srow.this_year or 0),
    )

    range_clause = ""
    range_params: dict[str, object] = {}
    if date_from is not None:
        range_clause += " AND business_day >= :date_from"
        range_params["date_from"] = date_from
    if date_to is not None:
        range_clause += " AND business_day <= :date_to"
        range_params["date_to"] = date_to

    if range_params:
        total = int(
            db.execute(
                text(
                    "SELECT COUNT(DISTINCT business_day) FROM sevadar_attendance "
                    f"WHERE sevadar_id = :sid AND deleted_at IS NULL{range_clause}"
                ),
                {"sid": sevadar_id, **range_params},
            ).scalar()
            or 0
        )
    else:
        total = lifetime_sessions

    rows = db.execute(
        text(
            f"""
            SELECT a.id, a.sevadar_id, a.scheduled_time, a.start_time, a.end_time,
                   a.event_time, a.event_end_time, a.business_day, a.source,
                   a.capture_method, a.provenance_confidence, a.recorded_at,
                   a.card_reference, a.import_batch_id, a.manual_reason,
                   area.name AS area_name,
                   {duration_minutes_expr("a.event_time", "a.event_end_time", db)} AS dur
            FROM sevadar_attendance a
            LEFT JOIN seva_area area ON area.id = a.seva_area_id
            WHERE a.sevadar_id = :sid AND a.deleted_at IS NULL
            {range_clause.replace("business_day", "a.business_day")}
            ORDER BY a.event_time DESC
            LIMIT :lim OFFSET :off
            """
        ),
        {"sid": sevadar_id, "lim": limit, "off": offset, **range_params},
    ).all()
    return AttendanceListResponse(total=total, summary=summary, items=[_record(r) for r in rows])


@router.post(
    "/{sevadar_id}/attendance",
    status_code=201,
    dependencies=[Depends(require_permission("attendance.write"))],
)
def record_attendance(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    body: AttendanceCreate,
) -> AttendanceRecord:
    """Record one manual attendance row for a sevadar.

    ``source`` and ``capture_method`` are assigned here, not accepted from the
    request body, so a client cannot claim a card scan.
    """
    return _record_attendance(
        db=db,
        current_user=current_user,
        access=access,
        sevadar_id=sevadar_id,
        body=body,
        source=AttendanceSource.MANUAL,
        capture_method=AttendanceCaptureMethod.MANUAL_ENTRY,
    )


def record_qr_attendance(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    body: AttendanceCreate,
    card_reference: str,
) -> AttendanceRecord:
    """Record one attendance row after server-side QR validation."""
    return _record_attendance(
        db=db,
        current_user=current_user,
        access=access,
        sevadar_id=sevadar_id,
        body=body,
        source=AttendanceSource.QR,
        capture_method=AttendanceCaptureMethod.CARD_SCAN,
        card_reference=card_reference,
        idempotent=True,
    )


def _record_attendance(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    body: AttendanceCreate,
    source: AttendanceSource,
    capture_method: AttendanceCaptureMethod,
    card_reference: str | None = None,
    idempotent: bool = False,
) -> AttendanceRecord:
    """Persist one attendance row after route-specific validation.

    ``start_time`` defaults to now. ``seva_area_id`` is left unset unless the
    caller explicitly provides one — attendance is the person's presence, not a
    seva, so we never infer an area from their current seva.
    """
    centre = _resolve_ops_centre_id(db, sevadar_id, body.centre_id)
    assert_centre_access(access, centre)
    if "attendance.write" not in access.permissions_for(centre):
        raise HTTPException(status_code=403, detail="Requires permission: attendance.write")
    assert_check_in_allowed(db, centre_id=centre, sevadar_id=sevadar_id)
    lock_active_sevadar(db, sevadar_id)

    # Interpret naive input at centre timezone, then persist UTC. Business date
    # remains centre-local so reporting survives date-boundary changes.
    centre_tz = centre_timezone(db, centre)
    try:
        start_time, event_time, business_day = _event_values(body.start_time, centre_tz)
        end_time, event_end_time, _ = (
            _event_values(body.end_time, centre_tz)
            if body.end_time
            else (
                None,
                None,
                business_day,
            )
        )
        scheduled_time = (
            _centre_utc_time(body.scheduled_time, centre_tz)
            if body.scheduled_time is not None
            else None
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    now_utc = utc_now().replace(tzinfo=None)
    if event_time > now_utc:
        raise HTTPException(status_code=422, detail="Check-in time cannot be in the future")
    if event_end_time is not None:
        if event_end_time > now_utc:
            raise HTTPException(status_code=422, detail="Check-out time cannot be in the future")
        if event_end_time <= event_time:
            raise HTTPException(status_code=422, detail="End time must be after start time")

    # Block a new check-in only while a session is still OPEN — you must check
    # out before checking in again. Multiple check-in/out cycles a day are fine.
    open_row = db.execute(
        text(
            "SELECT id, card_reference FROM sevadar_attendance WHERE sevadar_id = :sid "
            "AND deleted_at IS NULL AND end_time IS NULL "
            "AND business_day = :business_day LIMIT 1"
        ),
        {"sid": sevadar_id, "business_day": business_day},
    ).first()
    if open_row:
        if idempotent:
            # A closed session may start another cycle on same day by design.
            if open_row.card_reference != card_reference:
                raise HTTPException(status_code=409, detail="Already checked in — check out first")
            db.commit()
            return _attendance_record(db, open_row.id)
        raise HTTPException(status_code=409, detail="Already checked in — check out first")

    att = SevadarAttendance(
        sevadar_id=sevadar_id,
        centre_id=centre,
        seva_area_id=body.seva_area_id,
        scheduled_time=scheduled_time,
        start_time=start_time,
        end_time=end_time,
        source=source,
        capture_method=capture_method,
        provenance_confidence=AttendanceProvenanceConfidence.CONFIRMED,
        recorded_at=utc_now(),
        event_time=event_time,
        event_end_time=event_end_time,
        business_day=business_day,
        card_reference=card_reference,
        manual_reason=body.manual_reason if source == AttendanceSource.MANUAL else None,
        created_by=current_user.id,
    )
    try:
        with db.begin_nested():
            db.add(att)
            db.flush()
    except IntegrityError:
        raced_row = db.execute(
            text(
                "SELECT id, card_reference FROM sevadar_attendance WHERE sevadar_id = :sid "
                "AND deleted_at IS NULL AND end_time IS NULL "
                "AND business_day = :business_day LIMIT 1"
            ),
            {"sid": sevadar_id, "business_day": business_day},
        ).first()
        if raced_row is None:
            raise
        if idempotent and raced_row.card_reference == card_reference:
            db.commit()
            return _attendance_record(db, raced_row.id)
        raise HTTPException(status_code=409, detail="Already checked in — check out first")
    audit_service.record_registered(
        db,
        action="attendance.record",
        entity_type="sevadar_attendance",
        entity_id=att.id,
        actor_id=current_user.id,
        centre_id=centre,
        field="start_time",
        old_value=None,
        new_value=start_time,
        reason=body.manual_reason,
    )
    db.commit()
    att_id = att.id  # capture before any lazy refresh
    return _attendance_record(db, att_id)


def _attendance_record(db: SessionDep, attendance_id: str) -> AttendanceRecord:
    row = db.execute(
        text(
            f"""
            SELECT a.id, a.sevadar_id, a.scheduled_time, a.start_time, a.end_time,
                   a.event_time, a.event_end_time, a.business_day, a.source,
                   a.capture_method, a.provenance_confidence, a.recorded_at,
                   a.card_reference, a.import_batch_id, a.manual_reason,
                   area.name AS area_name,
                   {duration_minutes_expr("a.event_time", "a.event_end_time", db)} AS dur
            FROM sevadar_attendance a
            LEFT JOIN seva_area area ON area.id = a.seva_area_id
            WHERE a.id = :id
            """
        ),
        {"id": attendance_id},
    ).first()
    return _record(row)


@router.get(
    "/{sevadar_id}/attendance/today",
    dependencies=[Depends(require_permission("attendance.read"))],
)
def attendance_today(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    centre_id: str | None = Query(default=None),
) -> AttendanceTodayStatus:
    """Whether the sevadar currently has an OPEN session today: NONE / CHECKED_IN.

    Closed sessions don't block a new check-in, so after checking out the button
    returns to "Check in now" — multiple check-in/out cycles a day are allowed.
    """
    row, ops_centre = _resolve_open_attendance(
        db,
        sevadar_id=sevadar_id,
        requested_centre=centre_id,
    )
    centre = row.centre_id if row is not None else ops_centre
    assert_centre_access(access, centre)
    if row is None:
        return AttendanceTodayStatus(status="NONE")
    return AttendanceTodayStatus(
        status="CHECKED_IN",
        attendance_id=row.id,
        start_time=_api_utc(row.event_time),
    )


@router.post(
    "/{sevadar_id}/attendance/checkout",
    dependencies=[Depends(require_permission("attendance.write"))],
)
def checkout_attendance(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    centre_id: str | None = Query(default=None),
) -> AttendanceRecord:
    """Close today's open check-in by stamping its end_time (centre-local now)."""
    row, ops_centre = _resolve_open_attendance(
        db,
        sevadar_id=sevadar_id,
        requested_centre=centre_id,
    )
    centre = row.centre_id if row is not None else ops_centre
    assert_centre_access(access, centre)
    if row is None:
        raise HTTPException(status_code=409, detail="No open check-in for today")
    centre_tz = centre_timezone(db, centre)
    now_local, now_utc, _ = _event_values(datetime.now(centre_tz), centre_tz)
    db.execute(
        text(
            "UPDATE sevadar_attendance SET end_time = :now, event_end_time = :event_end_time, "
            "updated_at = CURRENT_TIMESTAMP, "
            "updated_by = :uid "
            "WHERE id = :id"
        ),
        {"now": now_local, "event_end_time": now_utc, "uid": current_user.id, "id": row.id},
    )
    audit_service.record_registered(
        db,
        action="attendance.checkout",
        entity_type="sevadar_attendance",
        entity_id=row.id,
        actor_id=current_user.id,
        centre_id=centre,
        field="end_time",
        old_value=None,
        new_value=now_local,
    )
    db.commit()
    duration = duration_minutes_expr("a.event_time", "a.event_end_time", db)
    out = db.execute(
        text(
            "SELECT a.id, a.sevadar_id, a.scheduled_time, a.start_time, a.end_time, "
            "a.event_time, a.event_end_time, a.business_day, a.source, "
            "a.capture_method, a.provenance_confidence, a.recorded_at, "
            "a.card_reference, a.import_batch_id, a.manual_reason, "
            f"area.name AS area_name, {duration} AS dur "
            "FROM sevadar_attendance a LEFT JOIN seva_area area ON area.id = a.seva_area_id "
            "WHERE a.id = :id"
        ),
        {"id": row.id},
    ).first()
    return _record(out)


def _require_reason(reason: str) -> str:
    stripped = reason.strip()
    if not stripped:
        raise HTTPException(status_code=422, detail="reason is required")
    return stripped


def _active_attendance(
    db: SessionDep,
    *,
    sevadar_id: str,
    attendance_id: str,
) -> SevadarAttendance:
    row = db.get(SevadarAttendance, attendance_id)
    if row is None or row.sevadar_id != sevadar_id:
        raise HTTPException(status_code=404, detail="Attendance record not found")
    if row.deleted_at is not None:
        raise HTTPException(status_code=409, detail="Attendance record is already void")
    return row


@router.post(
    "/{sevadar_id}/attendance/{attendance_id}/void",
    dependencies=[Depends(require_permission("attendance.delete"))],
)
def void_attendance(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    attendance_id: str,
    body: AttendanceVoidRequest,
) -> AttendanceRecord:
    """Void one attendance row. Original provenance is preserved; row is excluded from counts."""
    reason = _require_reason(body.reason)
    row = _active_attendance(db, sevadar_id=sevadar_id, attendance_id=attendance_id)
    assert_centre_access(access, row.centre_id)
    if "attendance.delete" not in access.permissions_for(row.centre_id):
        raise HTTPException(status_code=403, detail="Requires permission: attendance.delete")
    get_sevadar_status(db, sevadar_id, lock=True)
    now = utc_now()
    row.deleted_at = now
    row.void_reason = reason
    row.updated_by = current_user.id
    audit_service.record_registered(
        db,
        action="attendance.void",
        entity_type="sevadar_attendance",
        entity_id=row.id,
        actor_id=current_user.id,
        centre_id=row.centre_id,
        field="deleted_at",
        old_value=None,
        new_value=now.isoformat(),
        reason=reason,
    )
    db.commit()
    return _attendance_record(db, row.id)


@router.post(
    "/{sevadar_id}/attendance/{attendance_id}/correct",
    dependencies=[Depends(require_permission("attendance.write"))],
)
def correct_attendance(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    attendance_id: str,
    body: AttendanceCorrectRequest,
) -> AttendanceRecord:
    """Supersede one attendance row with corrected times linked to the original."""
    reason = _require_reason(body.reason)
    row = _active_attendance(db, sevadar_id=sevadar_id, attendance_id=attendance_id)
    assert_centre_access(access, row.centre_id)
    if "attendance.write" not in access.permissions_for(row.centre_id):
        raise HTTPException(status_code=403, detail="Requires permission: attendance.write")
    get_sevadar_status(db, sevadar_id, lock=True)

    centre_tz = centre_timezone(db, row.centre_id)
    start_source = (
        body.start_time if body.start_time is not None else (row.event_time or row.start_time)
    )
    end_source = (
        body.end_time if body.end_time is not None else (row.event_end_time or row.end_time)
    )
    try:
        start_time, event_time, business_day = _event_values(start_source, centre_tz)
        if end_source is not None:
            end_time, event_end_time, _ = _event_values(end_source, centre_tz)
        else:
            end_time, event_end_time = None, None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if event_end_time is not None and event_end_time < event_time:
        raise HTTPException(status_code=422, detail="End time must not precede start time")

    now = utc_now()
    row.deleted_at = now
    row.updated_by = current_user.id
    replacement = SevadarAttendance(
        sevadar_id=sevadar_id,
        centre_id=row.centre_id,
        seva_area_id=row.seva_area_id,
        scheduled_time=row.scheduled_time,
        start_time=start_time,
        end_time=end_time,
        event_time=event_time,
        event_end_time=event_end_time,
        business_day=business_day,
        source=AttendanceSource.MANUAL,
        capture_method=AttendanceCaptureMethod.MANUAL_ENTRY,
        provenance_confidence=AttendanceProvenanceConfidence.CONFIRMED,
        recorded_at=now,
        manual_reason=reason,
        corrects_attendance_id=row.id,
        created_by=current_user.id,
    )
    db.add(replacement)
    db.flush()
    row.superseded_by_id = replacement.id
    audit_service.record_registered(
        db,
        action="attendance.correct",
        entity_type="sevadar_attendance",
        entity_id=replacement.id,
        actor_id=current_user.id,
        centre_id=row.centre_id,
        field="corrects_attendance_id",
        old_value={"attendance_id": row.id, "event_time": row.event_time},
        new_value={
            "attendance_id": replacement.id,
            "event_time": event_time,
            "event_end_time": event_end_time,
        },
        reason=reason,
    )
    db.commit()
    return _attendance_record(db, replacement.id)


# ---------------------------------------------------------------------------
# Dashboard — aggregated attendance across a centre / period
# ---------------------------------------------------------------------------

dashboard_router = APIRouter(prefix="/attendance", tags=["attendance"])


def _attendance_where(
    access,
    centre_id: str | None,
    date_from: date | None,
    date_to: date | None,
    seva_area_id: str | None,
    sevadar_id: str | None,
    category: str | None,
    event_type_id: str | None = None,
    permission: str | None = None,
) -> tuple[list[str], dict] | None:
    """Shared filter-building for the dashboard + CSV export — same params,
    same semantics. Returns ``None`` if the caller's centre scope is empty."""
    scoped = (
        allowed_centre_ids_for_permission(access, permission, centre_id)
        if permission
        else allowed_centre_ids(access, centre_id)
    )
    if scoped is not None and not scoped:
        return None

    where = ["att.deleted_at IS NULL"]
    params: dict = {}
    if scoped is not None:
        ph = ",".join(f":c{i}" for i in range(len(scoped)))
        where.append(f"m.centre_id IN ({ph})")
        for i, cid in enumerate(scoped):
            params[f"c{i}"] = cid
    if date_from is not None:
        where.append("att.business_day >= :dfrom")
        params["dfrom"] = date_from
    if date_to is not None:
        where.append("att.business_day < :dto")
        params["dto"] = date_to + timedelta(days=1)  # inclusive of the 'to' day
    if seva_area_id:
        # Match attendance stamped with this area, OR sevadars with an ACTIVE
        # seva at this node / under it. Many migrated attendance rows have a
        # null seva_area_id even when the sevadar is assigned to the area.
        where.append(
            "(att.seva_area_id = :area OR EXISTS ("
            "SELECT 1 FROM seva s JOIN seva_area leaf ON leaf.id = s.seva_area_id "
            "LEFT JOIN seva_area p1 ON p1.id = leaf.parent_id "
            "LEFT JOIN seva_area p2 ON p2.id = p1.parent_id "
            "WHERE s.sevadar_id = att.sevadar_id AND s.status = 'ACTIVE' "
            "AND (leaf.id = :area OR p1.id = :area OR p2.id = :area)))"
        )
        params["area"] = seva_area_id
    if sevadar_id:
        where.append("att.sevadar_id = :sid")
        params["sid"] = sevadar_id
    if isinstance(event_type_id, str) and event_type_id:
        # Sevadars with an ACTIVE seva under this event type's area tree.
        where.append(
            "EXISTS (SELECT 1 FROM seva s JOIN seva_area leaf ON leaf.id = s.seva_area_id "
            "WHERE s.sevadar_id = att.sevadar_id AND s.status = 'ACTIVE' "
            "AND leaf.event_type_id = :event_type_id)"
        )
        params["event_type_id"] = event_type_id
    if category:
        # Sevadars with an ACTIVE seva under this category. Walk the area tree
        # (leaf -> area -> category) so it works whether the seva sits at depth
        # 2, 1 or 0, and matches every depth-0 node sharing the category name.
        # When event_type_id is also set, the EXISTS above already scoped the
        # event type; category name matching stays as before.
        where.append(
            "EXISTS (SELECT 1 FROM seva s JOIN seva_area leaf ON leaf.id = s.seva_area_id "
            "LEFT JOIN seva_area p1 ON p1.id = leaf.parent_id "
            "LEFT JOIN seva_area p2 ON p2.id = p1.parent_id "
            "WHERE s.sevadar_id = att.sevadar_id AND s.status = 'ACTIVE' "
            "AND ((leaf.depth = 2 AND p2.name = :cat) OR (leaf.depth = 1 AND p1.name = :cat) "
            "OR (leaf.depth = 0 AND leaf.name = :cat))"
            + (
                " AND leaf.event_type_id = :event_type_id"
                if isinstance(event_type_id, str) and event_type_id
                else ""
            )
            + ")"
        )
        params["cat"] = category
    return where, params


@dashboard_router.get(
    "/dashboard",
    dependencies=[Depends(require_permission("attendance.read"))],
)
def attendance_dashboard(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    centre_id: str | None = Query(default=None),
    date_from: date | None = Query(default=None, alias="from"),
    date_to: date | None = Query(default=None, alias="to"),
    seva_area_id: str | None = Query(default=None),
    sevadar_id: str | None = Query(default=None),
    category: str | None = Query(default=None, description="Seva category, e.g. 'Property'"),
    # Annotated so direct callers get None (not a Query() sentinel) when omitted.
    event_type_id: Annotated[
        str | None,
        Query(description="Event type id from the selected Event filter"),
    ] = None,
    top: int = Query(default=20, le=2000),
) -> AttendanceDashboard:
    """Aggregated attendance over a period: totals, monthly breakdown, by seva
    area, and top sevadars. All filters optional; ``from``/``to`` are inclusive.
    """
    filters = _attendance_where(
        access,
        centre_id,
        date_from,
        date_to,
        seva_area_id,
        sevadar_id,
        category,
        event_type_id=event_type_id,
    )
    if filters is None:
        return AttendanceDashboard(period_from=date_from, period_to=date_to)
    where, params = filters
    w = " AND ".join(where)
    month_bucket = month_bucket_expr("att.business_day", db)
    sevadar_name = full_name_expr("m.first_name", "m.last_name", db)
    base = (
        "FROM sevadar_attendance att "
        "JOIN sevadar sv ON sv.id = att.sevadar_id "
        "JOIN sangat m ON m.id = sv.sangat_id "
        "LEFT JOIN seva_area a ON a.id = att.seva_area_id "
        f"WHERE {w}"
    )

    total_days = db.execute(
        text(
            "SELECT COUNT(*) n "
            "FROM (SELECT DISTINCT att.sevadar_id, att.business_day "
            f"{base} AND att.business_day IS NOT NULL) AS day_rows"
        ),
        params,
    ).first()
    distinct_sevadars = db.execute(
        text(f"SELECT COUNT(DISTINCT att.sevadar_id) d {base}"), params
    ).first()
    months = db.execute(
        text(
            "SELECT day_rows.mo, COUNT(*) n "
            "FROM (SELECT DISTINCT att.sevadar_id, att.business_day, "
            f"{month_bucket} mo {base} "
            "AND att.business_day IS NOT NULL) AS day_rows "
            "GROUP BY day_rows.mo ORDER BY day_rows.mo"
        ),
        params,
    ).all()
    areas = db.execute(
        text(
            "SELECT day_rows.aid, day_rows.nm, COUNT(*) n "
            "FROM (SELECT DISTINCT att.sevadar_id, att.business_day, "
            "att.seva_area_id aid, COALESCE(a.name, 'General') nm "
            f"{base} AND att.business_day IS NOT NULL) AS day_rows "
            "GROUP BY day_rows.aid, day_rows.nm ORDER BY n DESC"
        ),
        params,
    ).all()
    sevadars = db.execute(
        text(
            "SELECT day_rows.sid, day_rows.nm, day_rows.birth_year, "
            "day_rows.mobile, day_rows.photo_file_id, COUNT(*) n "
            "FROM (SELECT DISTINCT att.sevadar_id sid, att.business_day, "
            f"{sevadar_name} nm, sv.birth_year, m.mobile, sv.photo_file_id {base} "
            "AND att.business_day IS NOT NULL) AS day_rows "
            "GROUP BY day_rows.sid, day_rows.nm, day_rows.birth_year, "
            "day_rows.mobile, day_rows.photo_file_id "
            "ORDER BY n DESC LIMIT :top"
        ),
        {**params, "top": top},
    ).all()

    # Per-month breakdown for those sevadars (drives the by-month table).
    months_by_sev: dict[str, dict[str, int]] = {}
    top_ids = [r.sid for r in sevadars]
    if top_ids:
        ph = ",".join(f":s{i}" for i in range(len(top_ids)))
        sp = {f"s{i}": sid for i, sid in enumerate(top_ids)}
        for r in db.execute(
            text(
                "SELECT day_rows.sid, day_rows.mo, COUNT(*) n "
                "FROM (SELECT DISTINCT att.sevadar_id sid, att.business_day, "
                f"{month_bucket} mo {base} "
                "AND att.business_day IS NOT NULL "
                f"AND att.sevadar_id IN ({ph})) AS day_rows "
                "GROUP BY day_rows.sid, day_rows.mo"
            ),
            {**params, **sp},
        ).all():
            months_by_sev.setdefault(r.sid, {})[r.mo] = int(r.n)

    categories = [
        r[0]
        for r in db.execute(
            text(
                "SELECT DISTINCT name FROM seva_area "
                "WHERE depth = 0 AND name IS NOT NULL ORDER BY name"
            )
        ).all()
    ]

    as_of_year = (
        centre_today(db, centre_id).year if centre_id is not None else database_today(db).year
    )

    return AttendanceDashboard(
        total_sessions=int(total_days.n or 0),
        distinct_sevadars=int(distinct_sevadars.d or 0),
        period_from=date_from,
        period_to=date_to,
        by_month=[MonthCount(month=r.mo, sessions=int(r.n)) for r in months],
        by_area=[AreaCount(seva_area_id=r.aid, name=r.nm, sessions=int(r.n)) for r in areas],
        by_sevadar=[
            SevadarCount(
                sevadar_id=r.sid,
                name=(r.nm or "—"),
                sessions=int(r.n),
                age=(as_of_year - int(r.birth_year)) if r.birth_year is not None else None,
                mobile=r.mobile,
                photo_url=_photo_url(r.photo_file_id, "thumbnail"),
                months=months_by_sev.get(r.sid, {}),
            )
            for r in sevadars
        ],
        categories=categories,
    )


@dashboard_router.get(
    "/dashboard/export",
    dependencies=[Depends(require_privileged_permission("attendance.export"))],
)
def export_attendance_csv(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    centre_id: str | None = Query(default=None),
    date_from: date | None = Query(default=None, alias="from"),
    date_to: date | None = Query(default=None, alias="to"),
    seva_area_id: str | None = Query(default=None),
    sevadar_id: str | None = Query(default=None),
    category: str | None = Query(default=None, description="Seva category, e.g. 'Property'"),
    event_type_id: Annotated[
        str | None,
        Query(description="Event type id from the selected Event filter"),
    ] = None,
) -> StreamingResponse:
    """CSV of attendance for the dashboard's filters — one row per sevadar
    with total sessions and a per-month breakdown, newest month last."""
    if centre_id is not None and db.get(Centre, centre_id) is None:
        raise HTTPException(status_code=422, detail="centre_id not found")
    export_scope = allowed_centre_ids_for_permission(access, "attendance.export", centre_id)
    filters = _attendance_where(
        access,
        centre_id,
        date_from,
        date_to,
        seva_area_id,
        sevadar_id,
        category,
        event_type_id=event_type_id,
        permission="attendance.export",
    )
    buf = io.StringIO()
    writer = csv.writer(buf)
    export_row_count = 0

    if filters is None:
        writer.writerow(["Sevadar", "Total Sessions"])
    else:
        where, params = filters
        w = " AND ".join(where)
        month_bucket = month_bucket_expr("att.business_day", db)
        sevadar_name = full_name_expr("m.first_name", "m.last_name", db)
        base = (
            "FROM sevadar_attendance att "
            "JOIN sevadar sv ON sv.id = att.sevadar_id "
            "JOIN sangat m ON m.id = sv.sangat_id "
            "LEFT JOIN seva_area a ON a.id = att.seva_area_id "
            f"WHERE {w}"
        )
        sevadars = db.execute(
            text(
                "SELECT day_rows.sid, day_rows.nm, COUNT(*) n "
                "FROM (SELECT DISTINCT att.sevadar_id sid, att.business_day, "
                f"{sevadar_name} nm {base} "
                "AND att.business_day IS NOT NULL) AS day_rows "
                "GROUP BY day_rows.sid, day_rows.nm ORDER BY day_rows.nm"
            ),
            params,
        ).all()
        export_row_count = len(sevadars)

        months_by_sev: dict[str, dict[str, int]] = {}
        all_months: set[str] = set()
        sevadar_ids = [r.sid for r in sevadars]
        if sevadar_ids:
            ph = ",".join(f":s{i}" for i in range(len(sevadar_ids)))
            sp = {f"s{i}": sid for i, sid in enumerate(sevadar_ids)}
            for r in db.execute(
                text(
                    "SELECT day_rows.sid, day_rows.mo, COUNT(*) n "
                    "FROM (SELECT DISTINCT att.sevadar_id sid, att.business_day, "
                    f"{month_bucket} mo {base} "
                    "AND att.business_day IS NOT NULL "
                    f"AND att.sevadar_id IN ({ph})) AS day_rows "
                    "GROUP BY day_rows.sid, day_rows.mo"
                ),
                {**params, **sp},
            ).all():
                months_by_sev.setdefault(r.sid, {})[r.mo] = int(r.n)
                all_months.add(r.mo)

        month_cols = sorted(all_months)
        writer.writerow(["Sevadar", "Total Sessions", *[export_month(mo) for mo in month_cols]])
        for r in sevadars:
            row_months = months_by_sev.get(r.sid, {})
            writer.writerow([r.nm or "—", int(r.n), *[row_months.get(mo, 0) for mo in month_cols]])

    buf.seek(0)
    fname = f"attendance_{date_from or 'all'}_{date_to or 'all'}.csv"
    audit_service.record_audit(
        db,
        entity_type="attendance_export",
        entity_id=new_uuid(),
        action="attendance.export",
        actor_id=current_user.id,
        centre_id=centre_id,
        field="export",
        old_value={
            "centres": "national" if export_scope is None else sorted(export_scope),
            "from": date_from,
            "to": date_to,
            "seva_area_id": seva_area_id,
            "sevadar_id": sevadar_id,
            "category": category,
            "event_type_id": event_type_id,
        },
        new_value=f"rows:{export_row_count}",
    )
    db.commit()
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@dashboard_router.get(
    "/register/export",
    responses={
        200: {
            "content": {"text/csv": {"schema": {"type": "string", "format": "binary"}}},
            "description": "CSV attendance register row export",
        }
    },
)
def export_attendance_register_csv(
    *,
    db: SessionDep,
    access: CurrentAccess,
    current_user: CurrentUser,
    auth_session: CurrentAuthSession,
    centre_id: str | None = Query(default=None),
    date_from: date | None = Query(default=None, alias="from"),
    date_to: date | None = Query(default=None, alias="to"),
    seva_area_id: str | None = Query(default=None),
    sevadar_id: str | None = Query(default=None),
    category: str | None = Query(default=None, description="Seva category, e.g. 'Property'"),
    event_type_id: Annotated[
        str | None,
        Query(description="Event type id from the selected Event filter"),
    ] = None,
    limit: int = Query(default=10000, ge=1, le=10000),
) -> Response:
    """Export one CSV row per attendance check-in/out (Spec 10 RPT-08).

    Distinct from ``/dashboard/export`` (month buckets) and RPT-01 report CSV.
    """
    filter_kwargs = {
        "centre_id": centre_id,
        "date_from": date_from,
        "date_to": date_to,
        "seva_area_id": seva_area_id,
        "sevadar_id": sevadar_id,
        "category": category,
        "event_type_id": event_type_id,
        "limit": limit,
    }
    freeze_kwargs = {
        "centre_id": centre_id,
        "date_from": date_from.isoformat() if date_from else None,
        "date_to": date_to.isoformat() if date_to else None,
        "seva_area_id": seva_area_id,
        "sevadar_id": sevadar_id,
        "category": category,
        "event_type_id": event_type_id,
        "limit": limit,
    }
    try:
        scoped = allowed_centre_ids_for_permission(access, "attendance.export", centre_id)
    except HTTPException:
        audit_centres = (
            {centre_id}
            if centre_id is not None
            else (None if access.is_national else set(access.centre_ids))
        )
        record_export_denied(
            db,
            actor_id=current_user.id,
            centre_id=(
                centre_id
                if centre_id is not None and db.get(Centre, centre_id) is not None
                else None
            ),
            filter_scope=freeze_filter_scope(
                db,
                allowed_centres=audit_centres,
                **freeze_kwargs,
            ),
            reason="attendance.export",
        )
        raise

    if centre_id is not None and db.get(Centre, centre_id) is None:
        record_export_denied(
            db,
            actor_id=current_user.id,
            centre_id=None,
            filter_scope=freeze_filter_scope(
                db,
                allowed_centres={centre_id},
                **freeze_kwargs,
            ),
            reason="invalid_centre",
        )
        raise HTTPException(status_code=422, detail="centre_id not found")

    def record_totp_denial() -> None:
        record_export_denied(
            db,
            actor_id=current_user.id,
            centre_id=centre_id,
            filter_scope=freeze_filter_scope(
                db,
                allowed_centres=None if scoped is None else set(scoped),
                **freeze_kwargs,
            ),
            reason="totp_assurance",
        )

    require_totp_assurance(
        auth_session,
        permission="attendance.export",
        on_denied=record_totp_denial,
    )

    allowed = None if scoped is None else set(scoped)
    try:
        result = build_attendance_register_export(
            db,
            actor_id=current_user.id,
            allowed_centres=allowed,
            centre_id_for_audit=centre_id,
            **filter_kwargs,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return Response(
        content=result.body,
        media_type="text/csv; charset=utf-8",
        headers=public_export_headers(result),
    )
