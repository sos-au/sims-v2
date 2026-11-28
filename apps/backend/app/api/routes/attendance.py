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
from app.models.attendance_review import AttendanceReviewCreate, AttendanceReviewEntryRead
from app.models.base import new_uuid
from app.models.centre import Centre
from app.services import audit_service
from app.services.attendance_filters import (
    EVENT_TYPE_CLAUSE,
    SEVA_AREA_CLAUSE,
    category_clause,
)
from app.services.attendance_register_export import (
    build_attendance_register_export,
    freeze_filter_scope,
    record_export_denied,
)
from app.services.attendance_review import (
    ReviewAssessment,
    assess_manual_entry,
    record_direct_backdated,
    review_required_detail,
    submit_review_entry,
    submitter_view,
)
from app.services.attendance_write import (
    ManualAttendanceValues,
    already_checked_in,
    get_sevadar_status,
    insert_manual_attendance,
    insert_qr_attendance,
    lock_active_sevadar,
    open_session,
)
from app.services.auth import EffectiveAccess
from app.services.card_messages import refusal, sevadar_label
from app.services.check_in_policy import assert_active_seva_rule, assert_check_in_allowed
from app.services.display_time import database_today, display_date, export_month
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
    # Imported v1 rows are history: they are never checked in or out live.
    return db.execute(
        text(
            "SELECT id, centre_id, event_time, end_time, business_day FROM sevadar_attendance "
            "WHERE sevadar_id = :sid AND deleted_at IS NULL "
            "AND business_day = :business_day AND end_time IS NULL AND source <> :legacy "
            "ORDER BY event_time DESC LIMIT 1"
        ),
        {
            "sid": sevadar_id,
            "business_day": business_day,
            "legacy": AttendanceSource.LEGACY.value,
        },
    ).first()


def _require_permission_at(
    access: CurrentAccess, permission: str, centre_id: str, action: str
) -> None:
    if permission in access.permissions_for(centre_id):
        return
    raise HTTPException(
        status_code=403,
        detail=refusal(
            action,
            "your role does not allow this at this centre",
            "Ask your administrator for access, then try again.",
        ),
    )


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


_DETAIL_PERMISSIONS = frozenset({"attendance.edit", "attendance.approve"})
_BRIDGE_AREA_NAME = "attendance register"


def can_see_attendance_details(access: EffectiveAccess, centre_id: str) -> bool:
    return bool(_DETAIL_PERMISSIONS & access.permissions_for(centre_id))


def sevadar_details_visible(db, access: EffectiveAccess, sevadar_id: str) -> bool:
    """One rule for every attendance response: the sevadar's home centre decides."""
    centre = _sevadar_centre_id(db, sevadar_id)
    return centre is not None and can_see_attendance_details(access, centre)


def _visible_area(name: str | None, *, show_details: bool) -> str | None:
    cleaned = (name or "").strip()
    if not show_details or not cleaned or cleaned.lower() == _BRIDGE_AREA_NAME:
        return None
    return name


def _record(row, *, show_details: bool) -> AttendanceRecord:
    event_time = _api_utc(row.event_time or row.start_time)
    event_end_time = _api_utc(row.event_end_time or row.end_time)
    return AttendanceRecord(
        id=row.id,
        sevadar_id=row.sevadar_id,
        seva_area=_visible_area(row.area_name, show_details=show_details),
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
        manual_reason=row.manual_reason if show_details else None,
        back_dated=bool(row.back_dated),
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
    show_details = sevadar_details_visible(db, access, sevadar_id)

    today = datetime.now(centre_timezone(db, centre)).date()
    year_start = date(today.year, 1, 1)
    next_year = date(today.year + 1, 1, 1)

    srow = db.execute(
        text(
            """
            SELECT COUNT(DISTINCT business_day) AS n,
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
                   a.card_reference, a.import_batch_id, a.manual_reason, a.back_dated,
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
    return AttendanceListResponse(
        total=total, summary=summary, items=[_record(r, show_details=show_details) for r in rows]
    )


def _attendance_values(body: AttendanceCreate, centre_tz: ZoneInfo) -> ManualAttendanceValues:
    """Interpret naive input at centre time and keep UTC; the business day stays centre-local."""
    try:
        start_time, event_time, business_day = _event_values(body.start_time, centre_tz)
        end_time, event_end_time = None, None
        if body.end_time:
            end_time, event_end_time, _ = _event_values(body.end_time, centre_tz)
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
    return ManualAttendanceValues(
        start_time=start_time,
        end_time=end_time,
        event_time=event_time,
        event_end_time=event_end_time,
        business_day=business_day,
        scheduled_time=scheduled_time,
        seva_area_id=body.seva_area_id,
    )


def _checked_attendance(
    db: SessionDep,
    *,
    access: CurrentAccess,
    sevadar_id: str,
    body: AttendanceCreate,
    permission: str,
) -> tuple[str, ManualAttendanceValues]:
    """Centre, permission, check-in rules and sevadar lock, then the entry's times.

    ``seva_area_id`` is never inferred: attendance is the person's presence, not a seva.
    """
    centre = _resolve_ops_centre_id(db, sevadar_id, body.centre_id)
    assert_centre_access(access, centre)
    action = "Check in" if permission == "attendance.qr" else "Record attendance"
    _require_permission_at(access, permission, centre, action)
    assert_check_in_allowed(
        db,
        centre_id=centre,
        sevadar_id=sevadar_id,
        include_active_seva=permission == "attendance.qr",
    )
    lock_active_sevadar(db, sevadar_id)
    values = _attendance_values(body, centre_timezone(db, centre))
    if permission != "attendance.qr":
        assert_active_seva_rule(
            db, centre_id=centre, sevadar_id=sevadar_id, on_day=values.business_day
        )
    return centre, values


def _assess_manual(
    db: SessionDep,
    *,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    centre: str,
    values: ManualAttendanceValues,
) -> ReviewAssessment:
    # An entry that could never be saved should not reach the approval queue.
    if open_session(db, sevadar_id=sevadar_id, business_day=values.business_day) is not None:
        raise already_checked_in()
    return assess_manual_entry(
        db,
        actor_id=current_user.id,
        access=access,
        centre_id=centre,
        business_day=values.business_day,
    )


@router.post(
    "/{sevadar_id}/attendance",
    status_code=201,
    dependencies=[Depends(require_permission("attendance.manual"))],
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
    request body, so a client cannot claim a card scan. An entry that is
    back-dated or over the daily cap is refused with 409
    ``ATTENDANCE_REVIEW_REQUIRED`` unless the user may approve at the centre.
    """
    centre, values = _checked_attendance(
        db, access=access, sevadar_id=sevadar_id, body=body, permission="attendance.manual"
    )
    assessment = _assess_manual(
        db,
        current_user=current_user,
        access=access,
        sevadar_id=sevadar_id,
        centre=centre,
        values=values,
    )
    if assessment.needs_review:
        raise HTTPException(status_code=409, detail=review_required_detail(assessment))
    row = insert_manual_attendance(
        db,
        centre_id=centre,
        sevadar_id=sevadar_id,
        values=values,
        created_by=current_user.id,
        actor_id=current_user.id,
        manual_reason=body.manual_reason,
        back_dated=assessment.back_dated,
    )
    if assessment.back_dated:
        record_direct_backdated(
            db,
            attendance=row,
            values=values,
            assessment=assessment,
            actor_id=current_user.id,
            reason=body.manual_reason,
        )
    attendance_id = row.id
    db.commit()
    return _attendance_record(
        db, attendance_id, show_details=sevadar_details_visible(db, access, sevadar_id)
    )


@router.post(
    "/{sevadar_id}/attendance/review-entries",
    status_code=201,
    dependencies=[Depends(require_permission("attendance.manual"))],
)
def submit_attendance_review(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    body: AttendanceReviewCreate,
) -> AttendanceReviewEntryRead:
    """Send a manual entry that needs review to the approvers. No attendance row is written."""
    centre, values = _checked_attendance(
        db, access=access, sevadar_id=sevadar_id, body=body, permission="attendance.manual"
    )
    assessment = _assess_manual(
        db,
        current_user=current_user,
        access=access,
        sevadar_id=sevadar_id,
        centre=centre,
        values=values,
    )
    if not assessment.needs_review:
        raise HTTPException(
            status_code=409,
            detail=refusal(
                "Send for approval",
                "this record no longer needs approval",
                "Close this message and save the record again.",
            ),
        )
    entry = submit_review_entry(
        db,
        actor_id=current_user.id,
        centre_id=centre,
        sevadar_id=sevadar_id,
        values=values,
        reason=body.reason,
        assessment=assessment,
    )
    db.commit()
    db.refresh(entry)
    return submitter_view(AttendanceReviewEntryRead.model_validate(entry, from_attributes=True))


def record_qr_attendance(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    body: AttendanceCreate,
    card_reference: str,
) -> AttendanceRecord:
    """Record one attendance row after server-side QR validation.

    A replay by the card that opened today's session returns that session.
    QR scans never use the manual entry limits or the review queue.
    """
    centre, values = _checked_attendance(
        db, access=access, sevadar_id=sevadar_id, body=body, permission="attendance.qr"
    )
    attendance_id = insert_qr_attendance(
        db,
        centre_id=centre,
        sevadar_id=sevadar_id,
        values=values,
        card_reference=card_reference,
        actor_id=current_user.id,
    )
    db.commit()
    return _attendance_record(
        db, attendance_id, show_details=sevadar_details_visible(db, access, sevadar_id)
    )


def _attendance_record(
    db: SessionDep, attendance_id: str, *, show_details: bool
) -> AttendanceRecord:
    row = db.execute(
        text(
            f"""
            SELECT a.id, a.sevadar_id, a.scheduled_time, a.start_time, a.end_time,
                   a.event_time, a.event_end_time, a.business_day, a.source,
                   a.capture_method, a.provenance_confidence, a.recorded_at,
                   a.card_reference, a.import_batch_id, a.manual_reason, a.back_dated,
                   area.name AS area_name,
                   {duration_minutes_expr("a.event_time", "a.event_end_time", db)} AS dur
            FROM sevadar_attendance a
            LEFT JOIN seva_area area ON area.id = a.seva_area_id
            WHERE a.id = :id
            """
        ),
        {"id": attendance_id},
    ).first()
    return _record(row, show_details=show_details)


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
    dependencies=[Depends(require_permission("attendance.manual"))],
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
    _require_permission_at(access, "attendance.manual", centre, "Check out")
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
            "a.card_reference, a.import_batch_id, a.manual_reason, a.back_dated, "
            f"area.name AS area_name, {duration} AS dur "
            "FROM sevadar_attendance a LEFT JOIN seva_area area ON area.id = a.seva_area_id "
            "WHERE a.id = :id"
        ),
        {"id": row.id},
    ).first()
    return _record(out, show_details=sevadar_details_visible(db, access, sevadar_id))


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
    return _attendance_record(
        db, row.id, show_details=sevadar_details_visible(db, access, sevadar_id)
    )


def _refuse_second_open_session(
    db: SessionDep, row: SevadarAttendance, *, sevadar_id: str, business_day: date
) -> None:
    other = open_session(db, sevadar_id=sevadar_id, business_day=business_day, exclude_id=row.id)
    if other is None:
        return
    person = db.execute(
        text(
            "SELECT g.first_name, g.last_name, s.card_id FROM sevadar s "
            "JOIN sangat g ON g.id = s.sangat_id WHERE s.id = :sid"
        ),
        {"sid": sevadar_id},
    ).first()
    label = sevadar_label(*person) if person else "This sevadar"
    raise HTTPException(
        status_code=409,
        detail=refusal(
            "Correct attendance",
            f"{label} already has an open check-in on {display_date(business_day)}",
            "Give this correction an end time, or close the other open check-in first.",
        ),
    )


@router.post(
    "/{sevadar_id}/attendance/{attendance_id}/correct",
    dependencies=[Depends(require_permission("attendance.edit"))],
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
    _require_permission_at(access, "attendance.edit", row.centre_id, "Correct attendance")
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
    if end_time is None:
        _refuse_second_open_session(db, row, sevadar_id=sevadar_id, business_day=business_day)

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
        back_dated=row.back_dated,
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
    return _attendance_record(
        db, replacement.id, show_details=sevadar_details_visible(db, access, sevadar_id)
    )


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
        where.append(SEVA_AREA_CLAUSE)
        params["area"] = seva_area_id
    if sevadar_id:
        where.append("att.sevadar_id = :sid")
        params["sid"] = sevadar_id
    has_event_type = isinstance(event_type_id, str) and bool(event_type_id)
    if has_event_type:
        where.append(EVENT_TYPE_CLAUSE)
        params["event_type_id"] = event_type_id
    if category:
        where.append(category_clause(with_event_type=has_event_type))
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
