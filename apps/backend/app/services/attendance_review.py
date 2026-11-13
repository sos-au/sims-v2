"""Rules that decide when a manual attendance entry waits for an approver.

Two triggers apply to manual entries only: the entry is more than the day
limit before the centre's today (back-dated), or the person has already saved
the daily cap of manual entries during the centre's today. A holder of
``attendance.approve`` at the centre is never queued.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func
from sqlmodel import Session, select

from app.core.time import centre_timezone, utc_now
from app.models.attendance import AttendanceSource, SevadarAttendance
from app.models.attendance_review import AttendanceReviewEntry, ReviewRoute, ReviewStatus
from app.models.system_setting import SystemSetting
from app.services import audit_service
from app.services.attendance_write import ManualAttendanceValues
from app.services.auth import EffectiveAccess
from app.services.card_messages import refusal

MAX_DAYS_BACK_KEY = "attendance.manual.max_days_back"
MAX_ENTRIES_PER_DAY_KEY = "attendance.manual.max_entries_per_day"
DEFAULT_LIMIT = 10
SETTING_MIN = 0
SETTING_MAX = 100
REVIEW_REQUIRED_CODE = "ATTENDANCE_REVIEW_REQUIRED"
APPROVE_PERMISSION = "attendance.approve"


@dataclass(frozen=True)
class ReviewSettings:
    max_days_back: int
    max_entries_per_day: int


@dataclass(frozen=True)
class ReviewAssessment:
    days_back: int
    back_dated: bool
    daily_count: int
    over_daily_cap: bool
    needs_review: bool
    limits: ReviewSettings


def review_settings(db: Session) -> ReviewSettings:
    rows = db.exec(
        select(SystemSetting).where(
            SystemSetting.key.in_((MAX_DAYS_BACK_KEY, MAX_ENTRIES_PER_DAY_KEY))
        )
    ).all()
    values = {row.key: row.value_int for row in rows}
    return ReviewSettings(
        max_days_back=values.get(MAX_DAYS_BACK_KEY, DEFAULT_LIMIT),
        max_entries_per_day=values.get(MAX_ENTRIES_PER_DAY_KEY, DEFAULT_LIMIT),
    )


def _store_setting(db: Session, *, key: str, field: str, value: int, actor_id: str) -> None:
    setting = db.exec(select(SystemSetting).where(SystemSetting.key == key)).first()
    old = setting.value_int if setting is not None else DEFAULT_LIMIT
    if setting is None:
        setting = SystemSetting(key=key, value_int=value, created_by=actor_id)
    setting.value_int = value
    setting.updated_by = actor_id
    db.add(setting)
    if old == value:
        return
    audit_service.record_registered(
        db,
        action="attendance.review_settings.update",
        entity_type="system_setting",
        entity_id=key,
        actor_id=actor_id,
        field=field,
        old_value=old,
        new_value=value,
    )


def set_review_settings(
    db: Session, *, max_days_back: int, max_entries_per_day: int, actor_id: str
) -> ReviewSettings:
    """Store both limits and audit each one that changed. Does not commit."""
    wanted = (
        (MAX_DAYS_BACK_KEY, "max_days_back", max_days_back),
        (MAX_ENTRIES_PER_DAY_KEY, "max_entries_per_day", max_entries_per_day),
    )
    for key, _field, value in wanted:
        if not SETTING_MIN <= value <= SETTING_MAX:
            raise ValueError(f"{key} must be between {SETTING_MIN} and {SETTING_MAX}")
    for key, field, value in wanted:
        _store_setting(db, key=key, field=field, value=value, actor_id=actor_id)
    db.flush()
    return review_settings(db)


def manual_entries_today(db: Session, *, actor_id: str, today: date, tz: ZoneInfo) -> int:
    """Manual rows the actor saved directly during ``today`` in ``tz``, at any centre.

    Corrections, QR and imports never count. Rows written by approving a
    queued entry carry the submitter as ``created_by`` but do not use their quota.
    """
    start = datetime.combine(today, time.min, tzinfo=tz)
    end = datetime.combine(today + timedelta(days=1), time.min, tzinfo=tz)
    approved_from_queue = select(AttendanceReviewEntry.attendance_id).where(
        AttendanceReviewEntry.route == ReviewRoute.QUEUED.value,
        AttendanceReviewEntry.attendance_id.is_not(None),
    )
    statement = (
        select(func.count())
        .select_from(SevadarAttendance)
        .where(
            # No deleted_at filter: only admins void, so enter-then-void cannot reset the cap.
            SevadarAttendance.created_by == actor_id,
            SevadarAttendance.source == AttendanceSource.MANUAL,
            SevadarAttendance.corrects_attendance_id.is_(None),
            SevadarAttendance.recorded_at >= start,
            SevadarAttendance.recorded_at < end,
            SevadarAttendance.id.not_in(approved_from_queue),
        )
    )
    return int(db.exec(statement).one())


def assess_manual_entry(
    db: Session,
    *,
    actor_id: str,
    access: EffectiveAccess,
    centre_id: str,
    business_day: date,
) -> ReviewAssessment:
    """Apply the day limit and daily cap at the centre's today."""
    limits = review_settings(db)
    tz = centre_timezone(db, centre_id)
    today = utc_now().astimezone(tz).date()
    days_back = (today - business_day).days
    back_dated = days_back > limits.max_days_back
    daily_count = manual_entries_today(db, actor_id=actor_id, today=today, tz=tz)
    over_daily_cap = daily_count >= limits.max_entries_per_day
    approver = APPROVE_PERMISSION in access.permissions_for(centre_id)
    return ReviewAssessment(
        days_back=days_back,
        back_dated=back_dated,
        daily_count=daily_count,
        over_daily_cap=over_daily_cap,
        needs_review=(back_dated or over_daily_cap) and not approver,
        limits=limits,
    )


def _back_dated_reason(max_days_back: int) -> str:
    if max_days_back == 0:
        return "this record is for a day before today"
    unit = "day" if max_days_back == 1 else "days"
    return f"this record is more than {max_days_back} {unit} old"


def _over_cap_reason(max_entries_per_day: int) -> str:
    if max_entries_per_day == 0:
        return "every manual record needs approval"
    unit = "record" if max_entries_per_day == 1 else "records"
    return f"you have already added {max_entries_per_day} manual {unit} today"


def review_required_detail(assessment: ReviewAssessment) -> dict[str, object]:
    """409 detail for a manual entry that must go to an approver."""
    limits = assessment.limits
    reasons = []
    if assessment.back_dated:
        reasons.append(_back_dated_reason(limits.max_days_back))
    if assessment.over_daily_cap:
        reasons.append(_over_cap_reason(limits.max_entries_per_day))
    return {
        "code": REVIEW_REQUIRED_CODE,
        "message": refusal(
            "Record attendance",
            " and ".join(reasons),
            "Send it for approval with a reason for the approver.",
        ),
        "back_dated": assessment.back_dated,
        "over_daily_cap": assessment.over_daily_cap,
        "days_back": assessment.days_back,
        "max_days_back": limits.max_days_back,
        "max_entries_per_day": limits.max_entries_per_day,
    }


def _review_entry(
    *,
    centre_id: str,
    sevadar_id: str,
    values: ManualAttendanceValues,
    assessment: ReviewAssessment,
    reason: str | None,
    route: ReviewRoute,
    status: ReviewStatus,
    requested_by: str,
) -> AttendanceReviewEntry:
    return AttendanceReviewEntry(
        centre_id=centre_id,
        sevadar_id=sevadar_id,
        start_time=values.start_time,
        end_time=values.end_time,
        event_time=values.event_time,
        event_end_time=values.event_end_time,
        business_day=values.business_day,
        seva_area_id=values.seva_area_id,
        scheduled_time=values.scheduled_time,
        reason=reason,
        days_back=assessment.days_back,
        limit_days=assessment.limits.max_days_back,
        back_dated=assessment.back_dated,
        over_daily_cap=assessment.over_daily_cap,
        daily_count=assessment.daily_count,
        daily_cap=assessment.limits.max_entries_per_day,
        route=route.value,
        status=status.value,
        requested_by=requested_by,
        requested_at=utc_now(),
        created_by=requested_by,
        updated_by=requested_by,
    )


def submit_review_entry(
    db: Session,
    *,
    actor_id: str,
    centre_id: str,
    sevadar_id: str,
    values: ManualAttendanceValues,
    reason: str,
    assessment: ReviewAssessment,
) -> AttendanceReviewEntry:
    """Queue one manual entry for an approver. Writes no attendance row. Does not commit."""
    entry = _review_entry(
        centre_id=centre_id,
        sevadar_id=sevadar_id,
        values=values,
        assessment=assessment,
        reason=reason,
        route=ReviewRoute.QUEUED,
        status=ReviewStatus.PENDING,
        requested_by=actor_id,
    )
    db.add(entry)
    db.flush()
    audit_service.record_registered(
        db,
        action="attendance.review.submit",
        entity_type="attendance_review_entry",
        entity_id=entry.id,
        actor_id=actor_id,
        centre_id=centre_id,
        field="status",
        old_value=None,
        new_value=ReviewStatus.PENDING.value,
        reason=reason,
    )
    return entry


def record_direct_backdated(
    db: Session,
    *,
    attendance: SevadarAttendance,
    values: ManualAttendanceValues,
    assessment: ReviewAssessment,
    actor_id: str,
    reason: str | None,
) -> AttendanceReviewEntry:
    """Keep an approver's own back-dated save as an approved DIRECT entry. Does not commit."""
    entry = _review_entry(
        centre_id=attendance.centre_id,
        sevadar_id=attendance.sevadar_id,
        values=values,
        assessment=assessment,
        reason=reason,
        route=ReviewRoute.DIRECT,
        status=ReviewStatus.APPROVED,
        requested_by=actor_id,
    )
    entry.decided_by = actor_id
    entry.decided_at = entry.requested_at
    entry.attendance_id = attendance.id
    db.add(entry)
    db.flush()
    audit_service.record_registered(
        db,
        action="attendance.backdated.record_direct",
        entity_type="attendance_review_entry",
        entity_id=entry.id,
        actor_id=actor_id,
        centre_id=attendance.centre_id,
        field="attendance_id",
        old_value=None,
        new_value=attendance.id,
        reason=reason,
    )
    return entry
