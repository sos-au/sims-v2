"""Active seva rule on manual attendance entries."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlmodel import Session, select

from app.models.attendance_review import AttendanceReviewEntry
from app.tests.test_active_seva_rule import (
    API,
    MESSAGE,
    _local,
    _operator,
    _rows,
    _rule,
    _seva,
    _today,
    _world,
)

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def test_manual_entry_refused_and_writes_nothing(authz_client, session: Session) -> None:
    centre, sevadar = _world(session)
    _rule(session, centre)
    user = _operator(session, centre, {"attendance.manual", "attendance.read"})
    authz_client.set_user(user)

    response = authz_client.post(f"{API}/sevadars/{sevadar.id}/attendance", json={})

    assert response.status_code == 409, response.text
    assert response.json()["detail"] == {"code": "NO_ACTIVE_SEVA", "message": MESSAGE}
    assert _rows(session, sevadar) == []
    assert session.exec(select(AttendanceReviewEntry)).all() == []


def test_manual_entry_is_checked_against_the_day_it_records(authz_client, session: Session) -> None:
    centre, sevadar = _world(session)
    _rule(session, centre)
    past = _today() - timedelta(days=3)
    _seva(session, centre, sevadar, start=past - timedelta(days=1), end=past + timedelta(days=1))
    user = _operator(session, centre, {"attendance.manual", "attendance.read"})
    authz_client.set_user(user)

    accepted = authz_client.post(
        f"{API}/sevadars/{sevadar.id}/attendance",
        json={"start_time": _local(past, 10), "end_time": _local(past, 11)},
    )
    assert accepted.status_code == 201, accepted.text

    today = authz_client.post(f"{API}/sevadars/{sevadar.id}/attendance", json={})
    assert today.status_code == 409
    assert today.json()["detail"]["code"] == "NO_ACTIVE_SEVA"


def test_send_for_approval_is_checked(authz_client, session: Session) -> None:
    centre, sevadar = _world(session)
    _rule(session, centre)
    user = _operator(session, centre, {"attendance.manual", "attendance.read"})
    authz_client.set_user(user)
    day = _today() - timedelta(days=20)

    response = authz_client.post(
        f"{API}/sevadars/{sevadar.id}/attendance/review-entries",
        json={"start_time": _local(day, 10), "reason": "Card was left at home."},
    )

    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "NO_ACTIVE_SEVA"
    assert session.exec(select(AttendanceReviewEntry)).all() == []


def test_checkout_and_void_still_work_with_rule_on(authz_client, session: Session) -> None:
    centre, sevadar = _world(session)
    user = _operator(
        session,
        centre,
        {"attendance.manual", "attendance.read", "attendance.edit", "attendance.delete"},
    )
    authz_client.set_user(user)
    day = _today()
    created = authz_client.post(f"{API}/sevadars/{sevadar.id}/attendance", json={})
    assert created.status_code == 201, created.text
    _rule(session, centre)

    out = authz_client.post(f"{API}/sevadars/{sevadar.id}/attendance/checkout")
    assert out.status_code == 200, out.text
    fixed = authz_client.post(
        f"{API}/sevadars/{sevadar.id}/attendance/{created.json()['id']}/correct",
        # Midnight of the check-in day is never after a check-out made "now".
        json={"reason": "Wrong start time", "start_time": _local(day, 0)},
    )
    assert fixed.status_code == 200, fixed.text
    voided = authz_client.post(
        f"{API}/sevadars/{sevadar.id}/attendance/{fixed.json()['id']}/void",
        json={"reason": "Entered in error"},
    )
    assert voided.status_code == 200, voided.text
