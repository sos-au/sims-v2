"""Sevadar attendance void and correct (supersede) flows."""

from __future__ import annotations

from datetime import datetime, time, timedelta

import pytest
from sqlmodel import Session, select

from app.models.attendance import AttendanceSource, SevadarAttendance
from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit, pytest.mark.regression]


def _centre_sevadar(session: Session) -> tuple[Centre, Sevadar]:
    centre = Centre(name="Corrections Centre", code="ATT-COR", state="VIC")
    session.add(centre)
    session.flush()
    sangat = Sangat(
        centre_id=centre.id,
        first_name="Attendee",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    session.add(sangat)
    session.flush()
    sevadar = Sevadar(sangat_id=sangat.id, status=SevadarStatus.ACTIVE)
    session.add(sevadar)
    session.commit()
    return centre, sevadar


def _attendance(
    session: Session,
    *,
    sevadar_id: str,
    centre_id: str,
    source: AttendanceSource = AttendanceSource.MANUAL,
    start: datetime | None = None,
) -> SevadarAttendance:
    start = start or datetime.combine(datetime.now().date(), time(9))
    row = SevadarAttendance(
        sevadar_id=sevadar_id,
        centre_id=centre_id,
        start_time=start,
        event_time=start,
        business_day=start.date(),
        end_time=start + timedelta(hours=2),
        event_end_time=start + timedelta(hours=2),
        source=source,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def _assign_role(session: Session, user: User, role: Role, centre_id: str) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def test_void_requires_delete_permission(authz_client, session: Session) -> None:
    centre, sevadar = _centre_sevadar(session)
    row = _attendance(session, sevadar_id=sevadar.id, centre_id=centre.id)
    user = User(username="att-coord", email="att-coord@example.invalid")
    session.add(user)
    session.commit()
    _assign_role(session, user, Role.COORDINATOR, centre.id)
    authz_client.set_user(user)

    response = authz_client.post(
        f"/api/v1/sevadars/{sevadar.id}/attendance/{row.id}/void",
        json={"reason": "duplicate entry"},
    )
    assert response.status_code == 403, response.text


def test_centre_admin_can_void_any_source(authz_client, session: Session) -> None:
    centre, sevadar = _centre_sevadar(session)
    row = _attendance(
        session,
        sevadar_id=sevadar.id,
        centre_id=centre.id,
        source=AttendanceSource.IMPORT,
    )
    user = User(username="att-admin", email="att-admin@example.invalid")
    session.add(user)
    session.commit()
    _assign_role(session, user, Role.CENTRE_ADMIN, centre.id)
    authz_client.set_user(user)

    response = authz_client.post(
        f"/api/v1/sevadars/{sevadar.id}/attendance/{row.id}/void",
        json={"reason": "imported in error"},
    )
    assert response.status_code == 200, response.text

    session.expire_all()
    voided = session.get(SevadarAttendance, row.id)
    assert voided is not None
    assert voided.deleted_at is not None
    assert voided.void_reason == "imported in error"

    audit = session.exec(
        select(AuditLog).where(
            AuditLog.action == "attendance.void",
            AuditLog.entity_id == row.id,
        )
    ).one()
    assert audit.reason == "imported in error"

    listed = authz_client.get(f"/api/v1/sevadars/{sevadar.id}/attendance")
    assert listed.status_code == 200
    assert listed.json()["total"] == 0


def test_centre_admin_can_void_cancelled_sevadar(authz_client, session: Session) -> None:
    centre, sevadar = _centre_sevadar(session)
    row = _attendance(session, sevadar_id=sevadar.id, centre_id=centre.id)
    sevadar.status = SevadarStatus.CANCELLED
    session.add(sevadar)
    session.commit()
    user = User(username="att-cancelled-admin", email="att-cancelled-admin@example.invalid")
    session.add(user)
    session.commit()
    _assign_role(session, user, Role.CENTRE_ADMIN, centre.id)
    authz_client.set_user(user)

    response = authz_client.post(
        f"/api/v1/sevadars/{sevadar.id}/attendance/{row.id}/void",
        json={"reason": "cancelled sevadar history correction"},
    )
    assert response.status_code == 200, response.text

    session.expire_all()
    voided = session.get(SevadarAttendance, row.id)
    assert voided is not None
    assert voided.deleted_at is not None


def test_void_rejects_empty_reason(authz_client, session: Session) -> None:
    centre, sevadar = _centre_sevadar(session)
    row = _attendance(session, sevadar_id=sevadar.id, centre_id=centre.id)
    user = User(username="att-admin2", email="att-admin2@example.invalid")
    session.add(user)
    session.commit()
    _assign_role(session, user, Role.CENTRE_ADMIN, centre.id)
    authz_client.set_user(user)

    response = authz_client.post(
        f"/api/v1/sevadars/{sevadar.id}/attendance/{row.id}/void",
        json={"reason": "   "},
    )
    assert response.status_code == 422, response.text


def test_correct_supersedes_with_linked_row(authz_client, session: Session) -> None:
    centre, sevadar = _centre_sevadar(session)
    start = datetime.combine(datetime.now().date() - timedelta(days=1), time(9))
    row = _attendance(session, sevadar_id=sevadar.id, centre_id=centre.id, start=start)
    user = User(username="att-writer", email="att-writer@example.invalid")
    session.add(user)
    session.commit()
    _assign_role(session, user, Role.CENTRE_ADMIN, centre.id)
    authz_client.set_user(user)

    corrected_start = start + timedelta(hours=1)
    corrected_end = start + timedelta(hours=3)
    response = authz_client.post(
        f"/api/v1/sevadars/{sevadar.id}/attendance/{row.id}/correct",
        json={
            "reason": "wrong check-in time",
            "start_time": corrected_start.isoformat(),
            "end_time": corrected_end.isoformat(),
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] != row.id

    session.expire_all()
    original = session.get(SevadarAttendance, row.id)
    replacement = session.get(SevadarAttendance, body["id"])
    assert original is not None and replacement is not None
    assert original.deleted_at is not None
    assert original.superseded_by_id == replacement.id
    assert replacement.corrects_attendance_id == original.id
    assert replacement.manual_reason == "wrong check-in time"

    audit = session.exec(
        select(AuditLog).where(
            AuditLog.action == "attendance.correct",
            AuditLog.entity_id == replacement.id,
        )
    ).one()
    assert audit.reason == "wrong check-in time"

    listed = authz_client.get(f"/api/v1/sevadars/{sevadar.id}/attendance")
    assert listed.status_code == 200
    payload = listed.json()
    assert payload["total"] == 1
    assert payload["items"][0]["id"] == replacement.id


def _open_legacy(session: Session, sevadar: Sevadar, centre: Centre, start: datetime):
    row = SevadarAttendance(
        sevadar_id=sevadar.id,
        centre_id=centre.id,
        start_time=start,
        event_time=start,
        business_day=start.date(),
        source=AttendanceSource.LEGACY,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def test_correct_refuses_second_open_session_on_same_day(authz_client, session: Session) -> None:
    centre, sevadar = _centre_sevadar(session)
    sevadar.card_id = "70001"
    session.add(sevadar)
    session.commit()
    day = datetime.combine(datetime.now().date() - timedelta(days=2), time(9))
    first = _open_legacy(session, sevadar, centre, day)
    second = _open_legacy(session, sevadar, centre, day + timedelta(hours=1))
    user = User(username="att-open-writer", email="att-open-writer@example.invalid")
    session.add(user)
    session.commit()
    _assign_role(session, user, Role.CENTRE_ADMIN, centre.id)
    authz_client.set_user(user)
    base = f"/api/v1/sevadars/{sevadar.id}/attendance"

    ok = authz_client.post(f"{base}/{first.id}/correct", json={"reason": "fix day"})
    assert ok.status_code == 200, ok.text

    blocked = authz_client.post(f"{base}/{second.id}/correct", json={"reason": "fix day"})
    assert blocked.status_code == 409, blocked.text
    shown = f"{day.day:02d} {day.strftime('%b %Y')}"
    assert blocked.json()["detail"] == (
        "Correct attendance cannot be completed because Attendee Kaur (card 70001) "
        f"already has an open check-in on {shown}. "
        "Give this correction an end time, or close the other open check-in first."
    )
    session.expire_all()
    unchanged = session.get(SevadarAttendance, second.id)
    assert unchanged is not None
    assert unchanged.deleted_at is None and unchanged.superseded_by_id is None
    count = session.exec(
        select(SevadarAttendance).where(SevadarAttendance.corrects_attendance_id == second.id)
    ).all()
    assert count == []

    closed = authz_client.post(
        f"{base}/{second.id}/correct",
        json={"reason": "fix day", "end_time": (day + timedelta(hours=26)).isoformat()},
    )
    assert closed.status_code == 200, closed.text
