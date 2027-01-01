"""Manual attendance review rules: day limit, daily cap, queue and submit."""

from __future__ import annotations

import os
import warnings
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import event, text
from sqlalchemy.exc import DBAPIError, SAWarning
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.core.time import utc_now
from app.models.attendance import (
    AttendanceCaptureMethod,
    AttendanceProvenanceConfidence,
    AttendanceSource,
    SevadarAttendance,
)
from app.models.attendance_review import AttendanceReviewEntry, ReviewRoute, ReviewStatus
from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.role_enum import Role, permission_id
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.system_setting import SystemSetting
from app.models.user import Role as RoleModel
from app.models.user import RolePermission, User, UserCentreRole
from app.services import attendance_review
from app.services.attendance_review import (
    MAX_DAYS_BACK_ENABLED_KEY,
    MAX_DAYS_BACK_KEY,
    MAX_ENTRIES_PER_DAY_ENABLED_KEY,
    MAX_ENTRIES_PER_DAY_KEY,
)
from app.services.auth import get_effective_access
from app.services.qr_credentials import issue_qr_credential

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]
API = "/api/v1"
MELBOURNE = ZoneInfo("Australia/Melbourne")
REVIEW_REQUIRED = "ATTENDANCE_REVIEW_REQUIRED"
REASON = "Card was left at home that day."


def _centre(session: Session, code: str = "REV") -> Centre:
    centre = Centre(name=f"Centre {code}", code=code, timezone="Australia/Melbourne")
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _sevadar(session: Session, centre_id: str, name: str = "Review") -> Sevadar:
    sangat = Sangat(centre_id=centre_id, first_name=name, last_name="Test")
    session.add(sangat)
    session.commit()
    sevadar = Sevadar(sangat_id=sangat.id, status=SevadarStatus.ACTIVE)
    session.add(sevadar)
    session.commit()
    session.refresh(sevadar)
    return sevadar


def _operator(session: Session, centre_id: str, codes: set[str], name: str = "operator") -> User:
    role = RoleModel(name=f"custom-{name}", label=name, owner_centre_id=centre_id)
    user = User(username=name, email=f"{name}@sims.org.au")
    session.add_all([role, user])
    session.commit()
    for code in codes:
        session.add(RolePermission(role_id=role.id, permission_id=permission_id(code)))
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre_id))
    session.commit()
    session.refresh(user)
    return user


def _system_role_user(session: Session, role: Role, centre_id: str | None, name: str) -> User:
    user = User(username=name, email=f"{name}@sims.org.au")
    session.add(user)
    session.commit()
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()
    session.refresh(user)
    return user


def _recorder(session: Session, centre_id: str) -> User:
    return _operator(session, centre_id, {"attendance.manual", "attendance.read"}, "recorder")


def _local(day: date, hour: int) -> str:
    return datetime(day.year, day.month, day.day, hour).isoformat()


def _centre_today() -> date:
    return datetime.now(MELBOURNE).date()


def _past_session(days_back: int) -> dict[str, str]:
    day = _centre_today() - timedelta(days=days_back)
    return {"start_time": _local(day, 10), "end_time": _local(day, 11)}


def _post(client, sevadar: Sevadar, body: dict):
    return client.post(f"{API}/sevadars/{sevadar.id}/attendance", json=body)


def _submit(client, sevadar: Sevadar, body: dict):
    return client.post(f"{API}/sevadars/{sevadar.id}/attendance/review-entries", json=body)


def _stored_row(
    session: Session,
    *,
    user: User,
    sevadar: Sevadar,
    centre: Centre,
    recorded_at: datetime | None = None,
    source: AttendanceSource = AttendanceSource.MANUAL,
    corrects: str | None = None,
) -> SevadarAttendance:
    when = recorded_at or utc_now()
    start = when - timedelta(hours=2)
    row = SevadarAttendance(
        sevadar_id=sevadar.id,
        centre_id=centre.id,
        start_time=start,
        end_time=start + timedelta(hours=1),
        event_time=start,
        event_end_time=start + timedelta(hours=1),
        business_day=start.astimezone(MELBOURNE).date(),
        source=source,
        capture_method=(
            AttendanceCaptureMethod.CARD_SCAN
            if source == AttendanceSource.QR
            else AttendanceCaptureMethod.MANUAL_ENTRY
        ),
        provenance_confidence=AttendanceProvenanceConfidence.CONFIRMED,
        recorded_at=when,
        corrects_attendance_id=corrects,
        created_by=user.id,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def _stored_rows(session: Session, count: int, **kwargs) -> None:
    for _ in range(count):
        _stored_row(session, **kwargs)


def enable_review_limits(session: Session, days: int = 10, cap: int = 10) -> None:
    """Turn both limits on; a migrated database starts with them off."""
    values = {
        MAX_DAYS_BACK_KEY: days,
        MAX_DAYS_BACK_ENABLED_KEY: 1,
        MAX_ENTRIES_PER_DAY_KEY: cap,
        MAX_ENTRIES_PER_DAY_ENABLED_KEY: 1,
    }
    for key, value in values.items():
        row = session.exec(select(SystemSetting).where(SystemSetting.key == key)).first()
        if row is None:
            row = SystemSetting(key=key, value_int=value)
        row.value_int = value
        session.add(row)
    session.commit()


def _entries(session: Session) -> list[AttendanceReviewEntry]:
    session.expire_all()
    return list(session.exec(select(AttendanceReviewEntry)).all())


def _attendance_rows(session: Session, sevadar: Sevadar) -> list[SevadarAttendance]:
    session.expire_all()
    return list(
        session.exec(select(SevadarAttendance).where(SevadarAttendance.sevadar_id == sevadar.id))
    )


def _audit(session: Session, action: str) -> list[AuditLog]:
    return list(session.exec(select(AuditLog).where(AuditLog.action == action)).all())


def _review_detail(response) -> dict:
    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail["code"] == REVIEW_REQUIRED
    return detail


def test_entry_within_limits_saves_directly(authz_client, session: Session):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    user = _recorder(session, centre.id)
    other = _sevadar(session, centre.id, "Other")
    _stored_rows(session, 8, user=user, sevadar=other, centre=centre)
    authz_client.set_user(user)

    response = _post(authz_client, sevadar, _past_session(9))

    assert response.status_code == 201, response.text
    assert response.json()["back_dated"] is True
    assert _entries(session) == []


def test_eleven_days_back_requires_review(authz_client, session: Session):
    centre = _centre(session)
    enable_review_limits(session)
    sevadar = _sevadar(session, centre.id)
    user = _recorder(session, centre.id)
    authz_client.set_user(user)

    detail = _review_detail(_post(authz_client, sevadar, _past_session(11)))

    assert detail["back_dated"] is True
    assert detail["over_daily_cap"] is False
    assert set(detail) == {"code", "message", "back_dated", "over_daily_cap"}
    assert detail["message"] == (
        "Record attendance cannot be completed because this record needs an approver's "
        "review. Give a reason and send it for approval."
    )
    assert not any(ch.isdigit() for ch in detail["message"])
    assert _attendance_rows(session, sevadar) == []
    assert _entries(session) == []


def test_eleventh_entry_today_requires_review(authz_client, session: Session):
    centre = _centre(session)
    enable_review_limits(session)
    sevadar = _sevadar(session, centre.id)
    user = _recorder(session, centre.id)
    authz_client.set_user(user)
    for days_back in range(1, 11):
        saved = _post(authz_client, sevadar, _past_session(days_back))
        assert saved.status_code == 201, saved.text

    detail = _review_detail(_post(authz_client, sevadar, {}))

    assert detail["over_daily_cap"] is True
    assert detail["back_dated"] is False
    assert set(detail) == {"code", "message", "back_dated", "over_daily_cap"}
    assert len(_attendance_rows(session, sevadar)) == 10


def test_corrections_and_qr_do_not_count_towards_cap(authz_client, session: Session):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    other = _sevadar(session, centre.id, "Other")
    user = _recorder(session, centre.id)
    _stored_rows(session, 6, user=user, sevadar=other, centre=centre, source=AttendanceSource.QR)
    for _ in range(6):
        original = _stored_row(session, user=user, sevadar=other, centre=centre)
        original.created_by = None
        session.add(original)
        session.commit()
        _stored_row(session, user=user, sevadar=other, centre=centre, corrects=original.id)
    authz_client.set_user(user)

    response = _post(authz_client, sevadar, {})

    assert response.status_code == 201, response.text
    access = get_effective_access(session, user.id)
    assessment = attendance_review.assess_manual_entry(
        session, actor_id=user.id, access=access, centre_id=centre.id, business_day=_centre_today()
    )
    assert assessment.daily_count == 1


def _approved_queued_row(
    session: Session, *, user: User, approver: User, sevadar: Sevadar, centre: Centre
) -> None:
    """A row an approver wrote for ``user`` by approving their queued entry."""
    row = _stored_row(session, user=user, sevadar=sevadar, centre=centre)
    session.add(
        AttendanceReviewEntry(
            centre_id=centre.id,
            sevadar_id=sevadar.id,
            start_time=row.start_time,
            event_time=row.event_time,
            business_day=row.business_day,
            reason=REASON,
            days_back=12,
            limit_days=10,
            back_dated=True,
            over_daily_cap=False,
            daily_count=0,
            daily_cap=10,
            route=ReviewRoute.QUEUED.value,
            status=ReviewStatus.APPROVED.value,
            requested_by=user.id,
            decided_by=approver.id,
            decided_at=utc_now(),
            attendance_id=row.id,
        )
    )
    session.commit()


def test_voided_entries_still_count_towards_cap(authz_client, session: Session):
    centre = _centre(session)
    enable_review_limits(session)
    sevadar = _sevadar(session, centre.id)
    other = _sevadar(session, centre.id, "Other")
    user = _recorder(session, centre.id)
    for _ in range(10):
        row = _stored_row(session, user=user, sevadar=other, centre=centre)
        row.deleted_at = utc_now()
        row.void_reason = "Entered in error"
        session.add(row)
        session.commit()
    authz_client.set_user(user)

    detail = _review_detail(_post(authz_client, sevadar, {}))

    assert detail["over_daily_cap"] is True


def test_correction_keeps_back_dated_flag(authz_client, session: Session):
    centre = _centre(session)
    enable_review_limits(session)
    sevadar = _sevadar(session, centre.id)
    admin = _system_role_user(session, Role.CENTRE_ADMIN, centre.id, "centre-admin")
    authz_client.set_user(admin)
    saved = _post(authz_client, sevadar, _past_session(15))
    assert saved.status_code == 201, saved.text
    day = _centre_today() - timedelta(days=15)

    corrected = authz_client.post(
        f"{API}/sevadars/{sevadar.id}/attendance/{saved.json()['id']}/correct",
        json={"reason": "Wrong check-out time", "end_time": _local(day, 12)},
    )

    assert corrected.status_code == 200, corrected.text
    assert corrected.json()["back_dated"] is True
    assert corrected.json()["modified"] is True
    replacement = session.get(SevadarAttendance, corrected.json()["id"])
    assert replacement is not None
    assert replacement.corrects_attendance_id == saved.json()["id"]
    assert replacement.back_dated is True


def test_entry_moved_to_an_earlier_day_is_modified_not_back_dated(authz_client, session: Session):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    admin = _system_role_user(session, Role.CENTRE_ADMIN, centre.id, "centre-admin")
    authz_client.set_user(admin)
    saved = _post(authz_client, sevadar, {})
    assert saved.status_code == 201, saved.text
    assert (saved.json()["back_dated"], saved.json()["modified"]) == (False, False)
    day = _centre_today() - timedelta(days=7)

    corrected = authz_client.post(
        f"{API}/sevadars/{sevadar.id}/attendance/{saved.json()['id']}/correct",
        json={
            "reason": "Entered on the wrong day",
            "start_time": _local(day, 10),
            "end_time": _local(day, 11),
        },
    )

    assert corrected.status_code == 200, corrected.text
    assert (corrected.json()["back_dated"], corrected.json()["modified"]) == (False, True)
    listed = authz_client.get(f"{API}/sevadars/{sevadar.id}/attendance")
    assert listed.status_code == 200, listed.text
    assert [(i["id"], i["modified"]) for i in listed.json()["items"]] == [
        (corrected.json()["id"], True)
    ]


def test_queued_entries_do_not_count_towards_cap(authz_client, session: Session):
    centre = _centre(session)
    enable_review_limits(session)
    sevadar = _sevadar(session, centre.id)
    other = _sevadar(session, centre.id, "Other")
    user = _recorder(session, centre.id)
    approver = _system_role_user(session, Role.CENTRE_ADMIN, centre.id, "approver")
    for _ in range(10):
        _approved_queued_row(session, user=user, approver=approver, sevadar=other, centre=centre)
    authz_client.set_user(user)
    for days_back in range(12, 22):
        queued = _submit(authz_client, sevadar, {**_past_session(days_back), "reason": REASON})
        assert queued.status_code == 201, queued.text

    response = _post(authz_client, sevadar, {})

    assert response.status_code == 201, response.text
    pending = [e for e in _entries(session) if e.status == ReviewStatus.PENDING.value]
    assert len(pending) == 10


def test_approver_never_queued_and_back_dated_flag_set(authz_client, session: Session):
    centre = _centre(session)
    enable_review_limits(session)
    sevadar = _sevadar(session, centre.id)
    admin = _system_role_user(session, Role.CENTRE_ADMIN, centre.id, "centre-admin")
    authz_client.set_user(admin)

    response = _post(authz_client, sevadar, _past_session(15))

    assert response.status_code == 201, response.text
    assert response.json()["back_dated"] is True
    [row] = _attendance_rows(session, sevadar)
    assert row.back_dated is True
    assert row.created_by == admin.id
    [entry] = _entries(session)
    assert entry.route == ReviewRoute.DIRECT.value
    assert entry.status == ReviewStatus.APPROVED.value
    assert entry.requested_by == admin.id
    assert entry.decided_by == admin.id
    assert entry.decided_at is not None
    assert entry.attendance_id == row.id
    assert entry.days_back == 15
    assert entry.limit_days == 10
    assert entry.back_dated is True
    [audit] = _audit(session, "attendance.backdated.record_direct")
    assert audit.entity_id == entry.id
    assert audit.created_by == admin.id
    [record_audit] = _audit(session, "attendance.record")
    assert record_audit.created_by == admin.id


def test_approver_has_no_daily_cap(authz_client, session: Session):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    admin = _system_role_user(session, Role.CENTRE_ADMIN, centre.id, "centre-admin")
    _stored_rows(session, 10, user=admin, sevadar=_sevadar(session, centre.id, "O"), centre=centre)
    authz_client.set_user(admin)

    response = _post(authz_client, sevadar, {})

    assert response.status_code == 201, response.text
    assert response.json()["back_dated"] is False
    assert _entries(session) == []


def test_submit_creates_pending_entry_and_no_attendance_row(authz_client, session: Session):
    centre = _centre(session)
    enable_review_limits(session)
    sevadar = _sevadar(session, centre.id)
    user = _recorder(session, centre.id)
    authz_client.set_user(user)
    body = _past_session(15)
    _review_detail(_post(authz_client, sevadar, body))

    response = _submit(authz_client, sevadar, {**body, "reason": f"  {REASON}  "})

    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["status"] == "PENDING"
    assert payload["route"] == "QUEUED"
    assert payload["reason"] == REASON
    assert payload["back_dated"] is True
    assert payload["over_daily_cap"] is False
    assert payload["days_back"] == 15
    assert payload["limit_days"] is None
    assert payload["daily_count"] is None
    assert payload["daily_cap"] is None
    assert payload["requested_by"] == user.id
    assert payload["attendance_id"] is None
    assert payload["decided_by"] is None
    assert payload["row_version"] == 1
    expected_day = _centre_today() - timedelta(days=15)
    assert payload["business_day"] == expected_day.isoformat()
    assert _attendance_rows(session, sevadar) == []
    [audit] = _audit(session, "attendance.review.submit")
    assert audit.entity_id == payload["id"]
    assert audit.created_by == user.id
    assert audit.reason == REASON


@pytest.mark.parametrize("reason", [None, "", "abc", "     ", "x" * 501])
def test_submit_requires_reason(authz_client, session: Session, reason: str | None):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    user = _recorder(session, centre.id)
    authz_client.set_user(user)
    body: dict = _past_session(15)
    if reason is not None:
        body["reason"] = reason

    response = _submit(authz_client, sevadar, body)

    assert response.status_code == 422, response.text
    assert _entries(session) == []


def test_submit_refuses_entry_that_needs_no_review(authz_client, session: Session):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    user = _recorder(session, centre.id)
    authz_client.set_user(user)

    response = _submit(authz_client, sevadar, {**_past_session(2), "reason": REASON})

    assert response.status_code == 409, response.text
    assert response.json()["detail"] == (
        "Send for approval cannot be completed because this record no longer needs "
        "approval. Close this message and save the record again."
    )
    assert _entries(session) == []


def test_qr_only_user_cannot_submit(authz_client, session: Session):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    user = _operator(session, centre.id, {"attendance.qr"}, "qr-only")
    authz_client.set_user(user)

    response = _submit(authz_client, sevadar, {**_past_session(15), "reason": REASON})

    assert response.status_code == 403, response.text
    assert _entries(session) == []


def test_pending_entry_not_in_dashboard_report_or_profile(authz_client, session: Session):
    centre = _centre(session)
    enable_review_limits(session)
    sevadar = _sevadar(session, centre.id)
    user = _recorder(session, centre.id)
    authz_client.set_user(user)
    queued = _submit(authz_client, sevadar, {**_past_session(15), "reason": REASON})
    assert queued.status_code == 201, queued.text

    listed = authz_client.get(f"{API}/sevadars/{sevadar.id}/attendance")
    dashboard = authz_client.get(f"{API}/attendance/dashboard", params={"centre_id": centre.id})

    assert listed.status_code == 200, listed.text
    assert listed.json()["total"] == 0
    assert listed.json()["items"] == []
    assert listed.json()["summary"]["total_sessions"] == 0
    assert dashboard.status_code == 200, dashboard.text
    assert dashboard.json()["total_sessions"] == 0
    assert dashboard.json()["distinct_sevadars"] == 0


def _frozen_at(monkeypatch: pytest.MonkeyPatch, instant: datetime) -> None:
    monkeypatch.setattr(attendance_review, "utc_now", lambda: instant)


def test_day_boundary_uses_centre_timezone(
    authz_client, session: Session, monkeypatch: pytest.MonkeyPatch
):
    centre = _centre(session)
    enable_review_limits(session)
    sevadar = _sevadar(session, centre.id)
    other = _sevadar(session, centre.id, "Other")
    user = _recorder(session, centre.id)
    authz_client.set_user(user)
    # 12:30 UTC on 10 Nov is 23:30 on 10 Nov in Melbourne (AEDT, UTC+11).
    _frozen_at(monkeypatch, datetime(2026, 11, 10, 12, 30, tzinfo=UTC))

    # 00:30 on 31 Oct in Melbourne is still 30 Oct in UTC: ten Melbourne days back.
    on_limit = {"start_time": "2026-10-31T00:30:00", "end_time": "2026-10-31T01:30:00"}
    assert _post(authz_client, sevadar, on_limit).status_code == 201
    past_limit = {"start_time": "2026-10-30T22:00:00", "end_time": "2026-10-30T23:00:00"}
    assert _review_detail(_post(authz_client, sevadar, past_limit))["back_dated"] is True

    # Melbourne's 10 Nov runs from 13:00 UTC on 9 Nov to 13:00 UTC on 10 Nov.
    early = datetime(2026, 11, 9, 13, 30, tzinfo=UTC)
    _stored_rows(session, 9, user=user, sevadar=other, centre=centre, recorded_at=early)
    day_before = datetime(2026, 11, 9, 12, 30, tzinfo=UTC)
    _stored_row(session, user=user, sevadar=other, centre=centre, recorded_at=day_before)
    access = get_effective_access(session, user.id)

    def assess(day: date):
        return attendance_review.assess_manual_entry(
            session, actor_id=user.id, access=access, centre_id=centre.id, business_day=day
        )

    first = assess(date(2026, 11, 10))
    assert (first.daily_count, first.over_daily_cap) == (9, False)
    late = datetime(2026, 11, 10, 12, 29, tzinfo=UTC)
    _stored_row(session, user=user, sevadar=other, centre=centre, recorded_at=late)
    second = assess(date(2026, 11, 10))
    assert (second.daily_count, second.over_daily_cap, second.needs_review) == (10, True, True)

    # One hour later it is 11 Nov in Melbourne but still 10 Nov in UTC.
    _frozen_at(monkeypatch, datetime(2026, 11, 10, 13, 30, tzinfo=UTC))
    next_day = assess(date(2026, 10, 31))
    assert (next_day.days_back, next_day.back_dated, next_day.daily_count) == (11, True, 0)


def test_label_marks_any_earlier_day_inside_the_day_limit(authz_client, session: Session):
    centre = _centre(session)
    enable_review_limits(session)
    sevadar = _sevadar(session, centre.id)
    user = _recorder(session, centre.id)
    authz_client.set_user(user)

    week_old = _post(authz_client, sevadar, _past_session(7))
    yesterday = _post(authz_client, sevadar, _past_session(1))
    today = _post(authz_client, sevadar, {})

    assert [r.status_code for r in (week_old, yesterday, today)] == [201, 201, 201]
    assert [r.json()["back_dated"] for r in (week_old, yesterday, today)] == [True, True, False]
    assert _entries(session) == []
    assert _audit(session, "attendance.backdated.record_direct") == []


def test_label_uses_the_centre_day_of_the_save(
    authz_client, session: Session, monkeypatch: pytest.MonkeyPatch
):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    user = _recorder(session, centre.id)
    authz_client.set_user(user)
    # 13:30 UTC on 10 Nov is 00:30 on 11 Nov in Melbourne (AEDT, UTC+11).
    _frozen_at(monkeypatch, datetime(2026, 11, 10, 13, 30, tzinfo=UTC))

    # 22:00 on 10 Nov in Melbourne: the UTC day of the save, one local day back.
    day_before = {"start_time": "2026-11-10T22:00:00", "end_time": "2026-11-10T22:30:00"}
    # 00:10 on 11 Nov in Melbourne: the local day of the save.
    same_day = {"start_time": "2026-11-11T00:10:00", "end_time": "2026-11-11T00:20:00"}

    assert _post(authz_client, sevadar, day_before).json()["back_dated"] is True
    assert _post(authz_client, sevadar, same_day).json()["back_dated"] is False


def test_zero_settings_queue_everything(authz_client, session: Session):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    user = _recorder(session, centre.id)
    national = _system_role_user(session, Role.NATIONAL_ADMIN, None, "national")
    admin = _system_role_user(session, Role.CENTRE_ADMIN, centre.id, "centre-admin")
    attendance_review.set_review_settings(
        session,
        max_days_back=0,
        max_days_back_enabled=True,
        max_entries_per_day=0,
        max_entries_per_day_enabled=True,
        actor_id=national.id,
    )
    session.commit()
    authz_client.set_user(user)

    now_detail = _review_detail(_post(authz_client, sevadar, {}))
    assert (now_detail["back_dated"], now_detail["over_daily_cap"]) == (False, True)
    past_detail = _review_detail(_post(authz_client, sevadar, _past_session(1)))
    assert (past_detail["back_dated"], past_detail["over_daily_cap"]) == (True, True)

    authz_client.set_user(admin)
    saved = _post(authz_client, sevadar, {})
    assert saved.status_code == 201, saved.text
    assert saved.json()["back_dated"] is False
    assert _entries(session) == []
    changes = _audit(session, "attendance.review_settings.update")
    assert {(a.entity_id, a.old_value, a.new_value) for a in changes} == {
        ("attendance.manual.max_days_back", "10", "0"),
        ("attendance.manual.max_days_back_enabled", "False", "True"),
        ("attendance.manual.max_entries_per_day", "10", "0"),
        ("attendance.manual.max_entries_per_day_enabled", "False", "True"),
    }
    assert all(a.created_by == national.id for a in changes)


def test_review_settings_reject_out_of_range(session: Session):
    national = _system_role_user(session, Role.NATIONAL_ADMIN, None, "national")
    for days, cap in ((-1, 10), (10, 101)):
        with pytest.raises(ValueError, match="between 0 and 100"):
            attendance_review.set_review_settings(
                session,
                max_days_back=days,
                max_days_back_enabled=True,
                max_entries_per_day=cap,
                max_entries_per_day_enabled=True,
                actor_id=national.id,
            )
    assert attendance_review.review_settings(session) == attendance_review.ReviewSettings(
        max_days_back=10,
        max_days_back_enabled=False,
        max_entries_per_day=10,
        max_entries_per_day_enabled=False,
    )


def test_qr_scan_ignores_limits(authz_client, session: Session):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    national = _system_role_user(session, Role.NATIONAL_ADMIN, None, "national")
    attendance_review.set_review_settings(
        session,
        max_days_back=0,
        max_days_back_enabled=True,
        max_entries_per_day=0,
        max_entries_per_day_enabled=True,
        actor_id=national.id,
    )
    token = issue_qr_credential(
        session, sevadar_id=sevadar.id, centre_id=centre.id, actor_id=national.id
    ).token
    session.commit()
    user = _operator(session, centre.id, {"attendance.qr", "attendance.manual"}, "gate")
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/qr-credentials/check-in", json={"token": token, "centre_id": centre.id}
    )

    assert response.status_code == 201, response.text
    assert response.json()["back_dated"] is False
    [row] = _attendance_rows(session, sevadar)
    assert row.source == AttendanceSource.QR
    assert row.back_dated is False
    assert _entries(session) == []


def _set_switches(session: Session, *, days_on: bool, cap_on: bool) -> None:
    enable_review_limits(session)
    for key, on in (
        (MAX_DAYS_BACK_ENABLED_KEY, days_on),
        (MAX_ENTRIES_PER_DAY_ENABLED_KEY, cap_on),
    ):
        row = session.exec(select(SystemSetting).where(SystemSetting.key == key)).one()
        row.value_int = int(on)
        session.add(row)
    session.commit()


def test_both_limits_off_saves_directly(authz_client, session: Session):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    other = _sevadar(session, centre.id, "Other")
    user = _recorder(session, centre.id)
    authz_client.set_user(user)

    old = _post(authz_client, sevadar, _past_session(31))
    _stored_rows(session, 10, user=user, sevadar=other, centre=centre)
    eleventh = _post(authz_client, sevadar, {})

    assert old.status_code == 201, old.text
    assert eleventh.status_code == 201, eleventh.text
    assert _entries(session) == []


def test_day_limit_off_cap_on(authz_client, session: Session):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    other = _sevadar(session, centre.id, "Other")
    user = _recorder(session, centre.id)
    _set_switches(session, days_on=False, cap_on=True)
    authz_client.set_user(user)

    old = _post(authz_client, sevadar, _past_session(31))
    _stored_rows(session, 10, user=user, sevadar=other, centre=centre)
    eleventh = _post(authz_client, sevadar, {})

    assert old.status_code == 201, old.text
    assert old.json()["back_dated"] is True
    assert eleventh.status_code == 409
    assert _review_detail(eleventh)["over_daily_cap"] is True


def test_cap_off_day_limit_on(authz_client, session: Session):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    other = _sevadar(session, centre.id, "Other")
    user = _recorder(session, centre.id)
    _set_switches(session, days_on=True, cap_on=False)
    authz_client.set_user(user)

    old = _post(authz_client, sevadar, _past_session(11))
    _stored_rows(session, 10, user=user, sevadar=other, centre=centre)
    today = _post(authz_client, sevadar, {})

    assert old.status_code == 409
    assert _review_detail(old)["back_dated"] is True
    assert today.status_code == 201, today.text


def test_approver_old_save_with_day_limit_off(authz_client, session: Session):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    admin = _system_role_user(session, Role.CENTRE_ADMIN, centre.id, "centre-admin")
    authz_client.set_user(admin)

    saved = _post(authz_client, sevadar, _past_session(200))

    assert saved.status_code == 201, saved.text
    assert saved.json()["back_dated"] is True
    [row] = _attendance_rows(session, sevadar)
    assert row.back_dated is True
    assert _entries(session) == []


# ---------------------------------------------------------------------------
# Migration 0146
# ---------------------------------------------------------------------------

PREVIOUS = "0145_role_all_centres"
REVISION = "0146_manual_attendance_review"


def _alembic(db_url: str, action: str, revision: str) -> None:
    previous = os.environ.get("DB_URL")
    os.environ["DB_URL"] = db_url
    try:
        config = Config("alembic.ini")
        config.set_main_option("sqlalchemy.url", db_url)
        getattr(command, action)(config, revision)
    finally:
        if previous is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous


def _engine(db_url: str):
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    return engine


def _attendance_schema(connection) -> tuple[set[str], set[str], set[tuple]]:
    """Triggers, indexes and foreign keys on sevadar_attendance.

    A batch rebuild of the table drops its triggers, so 0146 must not rebuild it.
    """
    triggers = set(
        connection.execute(
            text(
                "SELECT name FROM sqlite_master WHERE type = 'trigger' "
                "AND tbl_name = 'sevadar_attendance'"
            )
        ).scalars()
    )
    indexes = {row[1] for row in connection.execute(text("PRAGMA index_list(sevadar_attendance)"))}
    foreign_keys = {
        (row[2], row[3], row[4])
        for row in connection.execute(text("PRAGMA foreign_key_list(sevadar_attendance)"))
    }
    return triggers, indexes, foreign_keys


def _add_sentinel_trigger(connection) -> None:
    connection.execute(
        text(
            "CREATE TRIGGER trg_test_sentinel BEFORE UPDATE OF manual_reason "
            "ON sevadar_attendance WHEN NEW.manual_reason = 'blocked' "
            "BEGIN SELECT RAISE(ABORT, 'sentinel trigger fired'); END"
        )
    )


def _seed_attendance(engine) -> None:
    with Session(engine) as session:
        centre = Centre(id="c1", name="Centre", code="C1", timezone="Australia/Melbourne")
        sangat = Sangat(id="p1", centre_id="c1", first_name="Mig", last_name="Ration")
        session.add_all([centre, sangat, User(id="u1", username="u1", email="u1@sims.org.au")])
        session.flush()
        session.add(Sevadar(id="s1", sangat_id="p1", status=SevadarStatus.ACTIVE))
        session.commit()
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO sevadar_attendance (id, sevadar_id, centre_id, source, "
                "capture_method, provenance_confidence, recorded_at, business_day, "
                "created_at, updated_at) VALUES ('a1', 's1', 'c1', 'MANUAL', 'MANUAL_ENTRY', "
                "'CONFIRMED', CURRENT_TIMESTAMP, '2026-11-01', CURRENT_TIMESTAMP, "
                "CURRENT_TIMESTAMP)"
            )
        )


@pytest.mark.migration
def test_migration_seeds_settings_and_adds_back_dated_column(tmp_path: Path):
    db_url = f"sqlite:///{tmp_path / 'review.db'}"
    _alembic(db_url, "upgrade", PREVIOUS)
    engine = _engine(db_url)
    try:
        _seed_attendance(engine)
        with engine.begin() as connection:
            _add_sentinel_trigger(connection)
            before = _attendance_schema(connection)
        _alembic(db_url, "upgrade", REVISION)
        with engine.connect() as connection:
            settings = dict(
                connection.execute(text("SELECT key, value_int FROM system_setting")).all()
            )
            columns = {
                row[1]: row
                for row in connection.execute(text("PRAGMA table_info(sevadar_attendance)"))
            }
            back_dated = connection.execute(
                text("SELECT back_dated FROM sevadar_attendance WHERE id = 'a1'")
            ).scalar_one()
            indexes = {
                row[1]
                for row in connection.execute(text("PRAGMA index_list(attendance_review_entry)"))
            }
            after = _attendance_schema(connection)
        assert settings["attendance.manual.max_days_back"] == 10
        assert settings["attendance.manual.max_entries_per_day"] == 10
        assert settings["attendance.manual.max_days_back_enabled"] == 0
        assert settings["attendance.manual.max_entries_per_day_enabled"] == 0
        assert columns["back_dated"][3] == 1
        assert columns["back_dated"][4] == "0"
        assert back_dated == 0
        assert {
            "ix_attendance_review_entry_centre_status",
            "ix_attendance_review_entry_requester_status",
            "ix_attendance_review_entry_attendance_id",
        } <= indexes
        assert after == before
        assert "trg_test_sentinel" in after[0]
        assert "uq_sevadar_attendance_open_session" in after[1]
        with pytest.raises(DBAPIError, match="sentinel trigger fired"):
            with engine.begin() as connection:
                connection.execute(text("UPDATE sevadar_attendance SET manual_reason = 'blocked'"))
    finally:
        engine.dispose()


def _insert_review_row(connection) -> None:
    connection.execute(
        text(
            "INSERT INTO attendance_review_entry (id, centre_id, sevadar_id, start_time, "
            "event_time, business_day, reason, days_back, limit_days, back_dated, "
            "over_daily_cap, daily_count, daily_cap, route, status, requested_by, "
            "requested_at, row_version, created_at, updated_at) VALUES ('r1', 'c1', 's1', "
            "'2026-10-01 00:00:00', '2026-10-01 00:00:00', '2026-10-01', 'Late entry', 40, "
            "10, 1, 0, 0, 10, 'QUEUED', 'PENDING', 'u1', CURRENT_TIMESTAMP, 1, "
            "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        )
    )


@pytest.mark.migration
def test_migration_keeps_existing_settings_and_downgrade_refuses_review_rows(tmp_path: Path):
    db_url = f"sqlite:///{tmp_path / 'review-down.db'}"
    _alembic(db_url, "upgrade", PREVIOUS)
    engine = _engine(db_url)
    try:
        _seed_attendance(engine)
        with engine.begin() as connection:
            _add_sentinel_trigger(connection)
            before = _attendance_schema(connection)
            connection.execute(
                text(
                    "INSERT INTO system_setting (id, key, value_int, created_at, updated_at) "
                    "VALUES ('set-1', 'attendance.manual.max_days_back', 3, "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )
        _alembic(db_url, "upgrade", REVISION)
        with engine.begin() as connection:
            kept = connection.execute(
                text(
                    "SELECT value_int FROM system_setting "
                    "WHERE key = 'attendance.manual.max_days_back'"
                )
            ).scalar_one()
            _insert_review_row(connection)
        assert kept == 3
        with pytest.raises(RuntimeError, match="1 attendance approval entr"):
            _alembic(db_url, "downgrade", PREVIOUS)
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM attendance_review_entry"))
        _alembic(db_url, "downgrade", PREVIOUS)
        with engine.connect() as connection:
            columns = {
                row[1] for row in connection.execute(text("PRAGMA table_info(sevadar_attendance)"))
            }
            tables = set(
                connection.execute(
                    text("SELECT name FROM sqlite_master WHERE type = 'table'")
                ).scalars()
            )
            keys = set(connection.execute(text("SELECT key FROM system_setting")).scalars())
            after = _attendance_schema(connection)
        assert "back_dated" not in columns
        assert "attendance_review_entry" not in tables
        assert not {MAX_DAYS_BACK_KEY, MAX_ENTRIES_PER_DAY_KEY} & keys
        assert after == before
    finally:
        engine.dispose()


def _review_table_drift(db_url: str) -> list[tuple]:
    engine = _engine(db_url)

    def review_table_only(_obj, name, kind, *_rest) -> bool:
        return kind != "table" or name == "attendance_review_entry"

    try:
        with engine.connect() as connection:
            context = MigrationContext.configure(
                connection,
                opts={
                    "compare_type": True,
                    "compare_server_default": True,
                    "include_object": review_table_only,
                    "include_name": lambda name, kind, _parents: (
                        kind != "table" or name == "attendance_review_entry"
                    ),
                },
            )
            with warnings.catch_warnings():
                # An older attendance reconciliation FK cycle; unrelated to this table.
                warnings.filterwarnings(
                    "ignore", message="Cannot correctly sort tables", category=SAWarning
                )
                raw = compare_metadata(context, SQLModel.metadata)
    finally:
        engine.dispose()
    flat = [d for item in raw for d in (item if isinstance(item, list) else [item])]
    # AuditBase indexes created_by on the model; no migration has ever created it.
    return [d for d in flat if not (d[0] == "add_index" and d[1].columns.keys() == ["created_by"])]


@pytest.mark.migration
def test_review_model_matches_migration(tmp_path: Path):
    db_url = f"sqlite:///{tmp_path / 'review-drift.db'}"
    _alembic(db_url, "upgrade", REVISION)

    assert _review_table_drift(db_url) == []


def test_missing_switch_rows_read_as_off(session: Session):
    for key in (MAX_DAYS_BACK_ENABLED_KEY, MAX_ENTRIES_PER_DAY_ENABLED_KEY):
        row = session.exec(select(SystemSetting).where(SystemSetting.key == key)).first()
        if row is not None:
            session.delete(row)
    session.commit()

    settings = attendance_review.review_settings(session)

    assert (settings.max_days_back_enabled, settings.max_entries_per_day_enabled) == (False, False)
    assert (settings.max_days_back, settings.max_entries_per_day) == (10, 10)
    assert settings.queue_on is False


@pytest.mark.migration
def test_limits_off_after_migration(tmp_path: Path):
    db_url = f"sqlite:///{tmp_path / 'review-off.db'}"
    _alembic(db_url, "upgrade", REVISION)
    engine = _engine(db_url)
    try:
        with Session(engine) as db:
            settings = attendance_review.review_settings(db)
        assert (
            settings.max_days_back,
            settings.max_days_back_enabled,
            settings.max_entries_per_day,
            settings.max_entries_per_day_enabled,
        ) == (10, False, 10, False)
        assert settings.queue_on is False
    finally:
        engine.dispose()


@pytest.mark.migration
def test_0146_downgrade_removes_switches(tmp_path: Path):
    db_url = f"sqlite:///{tmp_path / 'review-switches.db'}"
    _alembic(db_url, "upgrade", REVISION)
    engine = _engine(db_url)
    try:
        with engine.connect() as connection:
            keys = set(connection.execute(text("SELECT key FROM system_setting")).scalars())
            columns = {
                row[1]: row
                for row in connection.execute(text("PRAGMA table_info(attendance_review_entry)"))
            }
        assert {MAX_DAYS_BACK_ENABLED_KEY, MAX_ENTRIES_PER_DAY_ENABLED_KEY} <= keys
        assert columns["decision_note_shared"][3] == 1
        _alembic(db_url, "downgrade", PREVIOUS)
        with engine.connect() as connection:
            keys = set(connection.execute(text("SELECT key FROM system_setting")).scalars())
            tables = set(
                connection.execute(
                    text("SELECT name FROM sqlite_master WHERE type = 'table'")
                ).scalars()
            )
        assert not set(attendance_review.SETTING_KEYS) & keys
        assert "attendance_review_entry" not in tables
    finally:
        engine.dispose()
