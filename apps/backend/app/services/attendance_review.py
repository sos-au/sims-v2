"""Rules that decide when a manual attendance entry waits for an approver.

Two triggers apply to manual entries only: the entry is more than the day
limit before the centre's today (past the day limit), or the person has already
saved the daily cap of manual entries during the centre's today. A holder of
``attendance.approve`` at the centre is never queued.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import func, text
from sqlalchemy import select as sa_select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import aliased
from sqlmodel import Session, select

from app.core.time import centre_timezone, utc_now
from app.models.attendance import AttendanceSource, SevadarAttendance
from app.models.attendance_review import (
    AttendanceReviewEntry,
    AttendanceReviewEntryRead,
    ReviewRoute,
    ReviewStatus,
)
from app.models.centre import Centre
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar
from app.models.system_setting import SystemSetting
from app.models.user import User
from app.services import audit_service
from app.services.attendance_write import (
    ALREADY_CHECKED_IN,
    ManualAttendanceValues,
    insert_manual_attendance,
)
from app.services.auth import EffectiveAccess
from app.services.card_messages import refusal
from app.services.display_time import database_time_zone, display_date

MAX_DAYS_BACK_KEY = "attendance.manual.max_days_back"
MAX_DAYS_BACK_ENABLED_KEY = "attendance.manual.max_days_back_enabled"
MAX_ENTRIES_PER_DAY_ENABLED_KEY = "attendance.manual.max_entries_per_day_enabled"
MAX_ENTRIES_PER_DAY_KEY = "attendance.manual.max_entries_per_day"
DEFAULT_LIMIT = 10
SETTING_KEYS = (
    MAX_DAYS_BACK_KEY,
    MAX_DAYS_BACK_ENABLED_KEY,
    MAX_ENTRIES_PER_DAY_KEY,
    MAX_ENTRIES_PER_DAY_ENABLED_KEY,
)
SETTING_MIN = 0
SETTING_MAX = 100
REVIEW_REQUIRED_CODE = "ATTENDANCE_REVIEW_REQUIRED"
APPROVE_PERMISSION = "attendance.approve"
SAVE_FAILED_MESSAGE = refusal(
    "Approve",
    "SIMS could not save this entry",
    "Try again; if it fails again, tell your administrator.",
)


@dataclass(frozen=True)
class ReviewSettings:
    max_days_back: int
    max_days_back_enabled: bool
    max_entries_per_day: int
    max_entries_per_day_enabled: bool

    @property
    def queue_on(self) -> bool:
        return self.max_days_back_enabled or self.max_entries_per_day_enabled


@dataclass(frozen=True)
class ReviewAssessment:
    days_back: int
    # Past the day limit: drives the queue and the DIRECT record, not the row label.
    back_dated: bool
    dated_before_today: bool
    daily_count: int
    over_daily_cap: bool
    needs_review: bool
    limits: ReviewSettings


def review_settings(db: Session) -> ReviewSettings:
    rows = db.exec(select(SystemSetting).where(SystemSetting.key.in_(SETTING_KEYS))).all()
    values = {row.key: row.value_int for row in rows}
    return ReviewSettings(
        max_days_back=values.get(MAX_DAYS_BACK_KEY, DEFAULT_LIMIT),
        max_days_back_enabled=bool(values.get(MAX_DAYS_BACK_ENABLED_KEY, 0)),
        max_entries_per_day=values.get(MAX_ENTRIES_PER_DAY_KEY, DEFAULT_LIMIT),
        max_entries_per_day_enabled=bool(values.get(MAX_ENTRIES_PER_DAY_ENABLED_KEY, 0)),
    )


def _store_setting(
    db: Session, *, key: str, field: str, value: int, default: int, actor_id: str
) -> None:
    setting = db.exec(select(SystemSetting).where(SystemSetting.key == key)).first()
    old = setting.value_int if setting is not None else default
    if setting is None:
        setting = SystemSetting(key=key, value_int=value, created_by=actor_id)
    setting.value_int = value
    setting.updated_by = actor_id
    db.add(setting)
    if old == value:
        return
    is_switch = field.endswith("_enabled")
    audit_service.record_registered(
        db,
        action="attendance.review_settings.update",
        entity_type="system_setting",
        entity_id=key,
        actor_id=actor_id,
        field=field,
        old_value=bool(old) if is_switch else old,
        new_value=bool(value) if is_switch else value,
    )


def set_review_settings(
    db: Session,
    *,
    max_days_back: int,
    max_days_back_enabled: bool,
    max_entries_per_day: int,
    max_entries_per_day_enabled: bool,
    actor_id: str,
) -> ReviewSettings:
    """Store both limits and their switches; audit each value that changed. Does not commit."""
    wanted = (
        (MAX_DAYS_BACK_ENABLED_KEY, "max_days_back_enabled", int(max_days_back_enabled), 0),
        (MAX_DAYS_BACK_KEY, "max_days_back", max_days_back, DEFAULT_LIMIT),
        (
            MAX_ENTRIES_PER_DAY_ENABLED_KEY,
            "max_entries_per_day_enabled",
            int(max_entries_per_day_enabled),
            0,
        ),
        (MAX_ENTRIES_PER_DAY_KEY, "max_entries_per_day", max_entries_per_day, DEFAULT_LIMIT),
    )
    for key, _field, value, _default in wanted:
        if not SETTING_MIN <= value <= SETTING_MAX:
            raise ValueError(f"{key} must be between {SETTING_MIN} and {SETTING_MAX}")
    for key, field, value, default in wanted:
        _store_setting(db, key=key, field=field, value=value, default=default, actor_id=actor_id)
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
    back_dated = limits.max_days_back_enabled and days_back > limits.max_days_back
    daily_count = manual_entries_today(db, actor_id=actor_id, today=today, tz=tz)
    over_daily_cap = (
        limits.max_entries_per_day_enabled and daily_count >= limits.max_entries_per_day
    )
    approver = APPROVE_PERMISSION in access.permissions_for(centre_id)
    return ReviewAssessment(
        days_back=days_back,
        back_dated=back_dated,
        dated_before_today=days_back > 0,
        daily_count=daily_count,
        over_daily_cap=over_daily_cap,
        needs_review=(back_dated or over_daily_cap) and not approver,
        limits=limits,
    )


def submitter_view(payload: AttendanceReviewEntryRead) -> AttendanceReviewEntryRead:
    """Drop the review limits and any comment not shared: only approvers may see them."""
    hidden: dict[str, Any] = {"limit_days": None, "daily_count": None, "daily_cap": None}
    if not payload.decision_note_shared:
        hidden["decision_note"] = None
    return payload.model_copy(update=hidden)


def review_required_detail(assessment: ReviewAssessment) -> dict[str, object]:
    """409 detail for a manual entry that must go to an approver.

    The limits stay out of it: the person entering attendance must not see them.
    """
    return {
        "code": REVIEW_REQUIRED_CODE,
        "message": refusal(
            "Record attendance",
            "this record needs an approver's review",
            "Give a reason and send it for approval.",
        ),
        "back_dated": assessment.back_dated,
        "over_daily_cap": assessment.over_daily_cap,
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
    """Keep an approver's own save past the day limit as an approved DIRECT entry.

    Does not commit.
    """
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


def _decision_error(status_code: int, action: str, reason: str, fix: str) -> HTTPException:
    return HTTPException(status_code=status_code, detail=refusal(action, reason, fix))


def _person_name(db: Session, user_id: str | None) -> str:
    user = db.get(User, user_id) if user_id else None
    if user is None:
        return "another approver"
    name = f"{user.first_name or ''} {user.last_name or ''}".strip()
    return name or user.username


def _already_decided(db: Session, entry: AttendanceReviewEntry, verb: str) -> HTTPException:
    decided = ReviewStatus(entry.status).value.lower()
    when = entry.decided_at or entry.requested_at
    day = display_date(when.astimezone(database_time_zone(db)).date())
    return _decision_error(
        409,
        verb,
        f"this entry was already {decided} by {_person_name(db, entry.decided_by)} on {day}",
        "Refresh the list to see entries still waiting.",
    )


def _load_pending_for_decision(
    db: Session,
    *,
    entry_id: str,
    expected_row_version: int,
    actor_id: str,
    access: EffectiveAccess,
    verb: str,
) -> AttendanceReviewEntry:
    """Lock the entry and check who may decide it and that it is still waiting."""
    # SQLite has one writer: this no-op write makes a second decider wait, then see the result.
    db.execute(
        text("UPDATE attendance_review_entry SET updated_at = updated_at WHERE id = :id"),
        {"id": entry_id},
    )
    entry = db.exec(
        select(AttendanceReviewEntry)
        .where(AttendanceReviewEntry.id == entry_id)
        .execution_options(populate_existing=True)
    ).first()
    if entry is None or entry.route != ReviewRoute.QUEUED.value:
        raise _decision_error(
            404,
            verb,
            "this entry no longer exists",
            "Refresh the list to see entries still waiting.",
        )
    if APPROVE_PERMISSION not in access.permissions_for(entry.centre_id):
        raise _decision_error(
            403,
            verb,
            "you cannot approve attendance at this centre",
            "Ask an approver at this centre to decide it.",
        )
    if entry.requested_by == actor_id:
        raise _decision_error(
            403,
            "Decide this entry",
            "you sent it yourself",
            "Ask another approver to decide it.",
        )
    if entry.status != ReviewStatus.PENDING.value:
        raise _already_decided(db, entry, verb)
    if entry.row_version != expected_row_version:
        raise _decision_error(
            409,
            verb,
            "this entry changed after you opened the list",
            "Refresh the list, then decide it again.",
        )
    return entry


def _mark_decided(
    entry: AttendanceReviewEntry,
    *,
    status: ReviewStatus,
    actor_id: str,
    note: str | None,
    share: bool,
) -> None:
    entry.status = status.value
    entry.decided_by = actor_id
    entry.decided_at = utc_now()
    entry.decision_note = note
    entry.decision_note_shared = share and note is not None
    entry.updated_by = actor_id
    entry.row_version += 1


def _entry_values(entry: AttendanceReviewEntry) -> ManualAttendanceValues:
    return ManualAttendanceValues(
        start_time=entry.start_time,
        end_time=entry.end_time,
        event_time=entry.event_time,
        event_end_time=entry.event_end_time,
        business_day=entry.business_day,
        scheduled_time=entry.scheduled_time,
        seva_area_id=entry.seva_area_id,
    )


def _failed_check_reason(exc: HTTPException, entry: AttendanceReviewEntry) -> str:
    detail = exc.detail
    if exc.status_code == 404:
        return "the sevadar record no longer exists"
    if detail == ALREADY_CHECKED_IN:
        return f"the sevadar already has an open check-in on {display_date(entry.business_day)}"
    if isinstance(detail, dict):
        gates = detail.get("gates") or []
        text_parts = [str(gate.get("detail", "")) for gate in gates if isinstance(gate, dict)]
        detail = "; ".join(part for part in text_parts if part) or str(detail.get("message", ""))
    return f"the sevadar can no longer be checked in ({str(detail).rstrip('. ')})"


def _failed_check_fix(exc: HTTPException) -> str:
    if exc.detail == ALREADY_CHECKED_IN:
        return "Close that session first, or reject this entry."
    if exc.status_code == 404:
        return "Reject this entry."
    return "Reject this entry, or fix the sevadar's record and approve it again."


def _write_approved_row(
    db: Session, entry: AttendanceReviewEntry, *, actor_id: str
) -> SevadarAttendance:
    try:
        with db.begin_nested():
            row = insert_manual_attendance(
                db,
                centre_id=entry.centre_id,
                sevadar_id=entry.sevadar_id,
                values=_entry_values(entry),
                created_by=entry.requested_by,
                actor_id=actor_id,
                manual_reason=entry.reason,
                # Days back at sending; the approval day does not make an entry late.
                back_dated=entry.days_back > 0,
            )
            return row
    except HTTPException as exc:
        if exc.status_code < 400:
            raise
        raise _decision_error(
            409, "Approve", _failed_check_reason(exc, entry), _failed_check_fix(exc)
        ) from exc


def approve_entry(
    db: Session,
    *,
    entry_id: str,
    expected_row_version: int,
    actor_id: str,
    access: EffectiveAccess,
    note: str | None = None,
    share_note: bool = False,
) -> AttendanceReviewEntry:
    """Write the row for a waiting entry as its submitter. Does not commit.

    A failed check leaves the entry waiting and writes nothing.
    """
    entry = _load_pending_for_decision(
        db,
        entry_id=entry_id,
        expected_row_version=expected_row_version,
        actor_id=actor_id,
        access=access,
        verb="Approve",
    )
    row = _write_approved_row(db, entry, actor_id=actor_id)
    _mark_decided(
        entry, status=ReviewStatus.APPROVED, actor_id=actor_id, note=note, share=share_note
    )
    entry.attendance_id = row.id
    db.add(entry)
    db.flush()
    _audit_decision(db, entry, action="attendance.review.approve", actor_id=actor_id, reason=note)
    return entry


def reject_entry(
    db: Session,
    *,
    entry_id: str,
    expected_row_version: int,
    actor_id: str,
    access: EffectiveAccess,
    note: str,
    share_note: bool = False,
) -> AttendanceReviewEntry:
    """Close a waiting entry with the approver's note. Writes no attendance row. Does not commit."""
    entry = _load_pending_for_decision(
        db,
        entry_id=entry_id,
        expected_row_version=expected_row_version,
        actor_id=actor_id,
        access=access,
        verb="Reject",
    )
    _mark_decided(
        entry, status=ReviewStatus.REJECTED, actor_id=actor_id, note=note, share=share_note
    )
    db.add(entry)
    db.flush()
    _audit_decision(db, entry, action="attendance.review.reject", actor_id=actor_id, reason=note)
    return entry


def _audit_decision(
    db: Session, entry: AttendanceReviewEntry, *, action: str, actor_id: str, reason: str | None
) -> None:
    audit_service.record_registered(
        db,
        action=action,
        entity_type="attendance_review_entry",
        entity_id=entry.id,
        actor_id=actor_id,
        centre_id=entry.centre_id,
        field="status",
        old_value=ReviewStatus.PENDING.value,
        new_value=entry.status,
        reason=reason,
    )


def bulk_approve(
    db: Session,
    *,
    items: list[tuple[str, int]],
    actor_id: str,
    access: EffectiveAccess,
) -> list[tuple[str, str | None]]:
    """Approve each entry on its own savepoint. Returns (id, error message or None). No commit."""
    results: list[tuple[str, str | None]] = []
    for entry_id, version in items:
        try:
            with db.begin_nested():
                approve_entry(
                    db,
                    entry_id=entry_id,
                    expected_row_version=version,
                    actor_id=actor_id,
                    access=access,
                )
            results.append((entry_id, None))
        except HTTPException as exc:
            results.append((entry_id, _error_message(exc)))
        except SQLAlchemyError:
            results.append((entry_id, SAVE_FAILED_MESSAGE))
    return results


def _error_message(exc: HTTPException) -> str:
    if isinstance(exc.detail, str):
        return exc.detail
    return refusal("Approve", "the entry could not be checked", "Refresh the list, then try again.")


def duplicate_flags(db: Session, entries: list[AttendanceReviewEntry]) -> dict[str, bool]:
    """Entry id to whether another waiting entry or a live record has the same person and day."""
    if not entries:
        return {}
    sevadar_ids = {entry.sevadar_id for entry in entries}
    days = {entry.business_day for entry in entries}
    pending = db.exec(
        select(AttendanceReviewEntry).where(
            AttendanceReviewEntry.status == ReviewStatus.PENDING.value,
            AttendanceReviewEntry.sevadar_id.in_(sevadar_ids),  # type: ignore[attr-defined]  # SQLModel column API
        )
    ).all()
    recorded = {
        (sevadar_id, day)
        for sevadar_id, day in db.exec(
            select(SevadarAttendance.sevadar_id, SevadarAttendance.business_day).where(
                SevadarAttendance.deleted_at.is_(None),  # type: ignore[union-attr]  # SQLModel column API
                SevadarAttendance.sevadar_id.in_(sevadar_ids),  # type: ignore[attr-defined]  # SQLModel column API
                SevadarAttendance.business_day.in_(days),  # type: ignore[attr-defined]  # SQLModel column API
            )
        ).all()
    }
    flags: dict[str, bool] = {}
    for entry in entries:
        key = (entry.sevadar_id, entry.business_day)
        others = [
            row
            for row in pending
            if (row.sevadar_id, row.business_day) == key and row.id != entry.id
        ]
        flags[entry.id] = bool(others) or key in recorded
    return flags


def waiting_filter(centre_ids: list[str] | None, *, exclude_user_id: str):
    clauses = [
        AttendanceReviewEntry.status == ReviewStatus.PENDING.value,
        AttendanceReviewEntry.route == ReviewRoute.QUEUED.value,
        AttendanceReviewEntry.requested_by != exclude_user_id,
    ]
    if centre_ids is not None:
        clauses.append(AttendanceReviewEntry.centre_id.in_(centre_ids))  # type: ignore[attr-defined]  # SQLModel column API
    return clauses


def list_entries(
    db: Session, *, clauses: list, newest_first: bool, limit: int, offset: int
) -> tuple[list[AttendanceReviewEntry], int]:
    total = int(
        db.exec(select(func.count()).select_from(AttendanceReviewEntry).where(*clauses)).one()
    )
    order = (
        AttendanceReviewEntry.requested_at.desc()  # type: ignore[attr-defined]  # SQLModel column API
        if newest_first
        else AttendanceReviewEntry.requested_at.asc()  # type: ignore[attr-defined]  # SQLModel column API
    )
    rows = db.exec(
        select(AttendanceReviewEntry)
        .where(*clauses)
        .order_by(order, AttendanceReviewEntry.id)
        .limit(limit)
        .offset(offset)
    ).all()
    return list(rows), total


def _user_label(first: str | None, last: str | None, username: str | None) -> str | None:
    if username is None:
        return None
    return f"{first or ''} {last or ''}".strip() or username


def display_fields(
    db: Session, entries: list[AttendanceReviewEntry]
) -> dict[str, dict[str, str | None]]:
    """Names for a page of entries, from one joined query."""
    if not entries:
        return {}
    requester = aliased(User)
    decider = aliased(User)
    columns: list[Any] = [
        AttendanceReviewEntry.id,
        Sangat.first_name,
        Sangat.last_name,
        Sangat.preferred_name,
        Sevadar.card_id,
        Centre.name,
        requester.first_name,
        requester.last_name,
        requester.username,
        decider.first_name,
        decider.last_name,
        decider.username,
    ]
    rows = db.execute(
        sa_select(*columns)
        .join(Sevadar, Sevadar.id == AttendanceReviewEntry.sevadar_id)
        .join(Sangat, Sangat.id == Sevadar.sangat_id)
        .join(Centre, Centre.id == AttendanceReviewEntry.centre_id)
        .join(requester, requester.id == AttendanceReviewEntry.requested_by)
        .outerjoin(decider, decider.id == AttendanceReviewEntry.decided_by)
        .where(AttendanceReviewEntry.id.in_([entry.id for entry in entries]))  # type: ignore[attr-defined]  # SQLModel column API
    ).all()
    result: dict[str, dict[str, str | None]] = {}
    for row in rows:
        full = " ".join(part for part in (row[1], row[2]) if part).strip()
        result[row[0]] = {
            "sevadar_name": full or (row[3] or "").strip() or None,
            "card_id": row[4],
            "centre_name": row[5],
            "requested_by_name": _user_label(row[6], row[7], row[8]),
            "decided_by_name": _user_label(row[9], row[10], row[11]),
        }
    return result
