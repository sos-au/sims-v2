"""Sangat attendance API boundary and centre-scope contract."""

from __future__ import annotations

from datetime import date

import pytest
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat_attendance import SangatAttendance
from app.models.seva_area import Event, EventType
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole

API = "/api/v1/sangat-attendance"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit, pytest.mark.regression]


def _make_user(session: Session, email: str) -> User:
    user = User(username=email.split("@", 1)[0], email=email)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _assign(session: Session, user: User, role: Role, centre_id: str) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def _make_centre(session: Session, code: str) -> Centre:
    centre = Centre(name=f"Centre {code}", code=code)
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _make_satsang_event(session: Session, centre: Centre) -> Event:
    event_type = EventType(code="REGS", name="Regular Satsang")
    session.add(event_type)
    session.commit()
    event = Event(
        centre_id=centre.id,
        event_type_id=event_type.id,
        name="Regular Satsang",
        start_date=date(2020, 1, 1),
    )
    session.add(event)
    session.commit()
    session.refresh(event)
    return event


def test_list_rejects_invalid_pagination(authz_client, session: Session) -> None:
    centre = _make_centre(session, "SANGAT-LIMIT")
    user = _make_user(session, "sangat-limit@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre.id)
    authz_client.set_user(user)

    for params in ({"limit": 0}, {"offset": -1}):
        response = authz_client.get(API, params=params)
        assert response.status_code == 422


def test_create_rejects_centre_without_attendance_write_permission(
    authz_client, session: Session
) -> None:
    permitted_centre = _make_centre(session, "SANGAT-PERMITTED")
    denied_centre = _make_centre(session, "SANGAT-DENIED")
    user = _make_user(session, "sangat-scope@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, permitted_centre.id)
    authz_client.set_user(user)

    response = authz_client.post(
        API,
        json={
            "centre_id": denied_centre.id,
            "attendance_date": "2020-01-01",
        },
    )

    assert response.status_code == 403


def test_create_rejects_future_attendance_date(authz_client, session: Session) -> None:
    centre = _make_centre(session, "SANGAT-FUTURE")
    user = _make_user(session, "sangat-future@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre.id)
    authz_client.set_user(user)

    response = authz_client.post(
        API,
        json={
            "centre_id": centre.id,
            "attendance_date": "2999-01-01",
        },
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "Attendance date cannot be in the future"


def test_list_pagination_stably_orders_entries(authz_client, session: Session) -> None:
    centre = _make_centre(session, "SANGAT-PAGE")
    entries = [
        SangatAttendance(centre_id=centre.id, attendance_date=date(2020, 1, 1)),
        SangatAttendance(centre_id=centre.id, attendance_date=date(2020, 1, 2)),
    ]
    session.add_all(entries)
    session.commit()
    user = _make_user(session, "sangat-page@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre.id)
    authz_client.set_user(user)

    first = authz_client.get(API, params={"centre_id": centre.id, "limit": 1, "offset": 0})
    second = authz_client.get(API, params={"centre_id": centre.id, "limit": 1, "offset": 1})

    assert first.status_code == 200
    assert second.status_code == 200
    assert {first.json()["items"][0]["id"], second.json()["items"][0]["id"]} == {
        entry.id for entry in entries
    }


def test_list_limits_results_to_centres_with_attendance_read_permission(
    authz_client, session: Session
) -> None:
    permitted_centre = _make_centre(session, "SANGAT-READ")
    denied_centre = _make_centre(session, "SANGAT-NO-READ")
    permitted_event = _make_satsang_event(session, permitted_centre)
    denied_event = Event(
        centre_id=denied_centre.id,
        event_type_id=permitted_event.event_type_id,
        name="Other Satsang",
        start_date=date(2020, 1, 1),
    )
    session.add(denied_event)
    session.flush()
    permitted_entry = SangatAttendance(
        centre_id=permitted_centre.id,
        attendance_date=date(2020, 1, 1),
    )
    session.add_all(
        [
            permitted_entry,
            SangatAttendance(
                centre_id=denied_centre.id,
                attendance_date=date(2020, 1, 1),
            ),
        ]
    )
    session.commit()
    user = _make_user(session, "sangat-read@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, permitted_centre.id)
    authz_client.set_user(user)

    response = authz_client.get(API)

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [permitted_entry.id]


def test_export_limits_results_to_centres_with_attendance_export_permission(
    authz_client, session: Session
) -> None:
    permitted_centre = _make_centre(session, "SANGAT-EXPORT")
    denied_centre = _make_centre(session, "SANGAT-NO-EXPORT")
    permitted_entry = SangatAttendance(
        centre_id=permitted_centre.id,
        attendance_date=date(2020, 1, 1),
        cars=11,
    )
    session.add_all(
        [
            permitted_entry,
            SangatAttendance(
                centre_id=denied_centre.id,
                attendance_date=date(2020, 1, 2),
                cars=22,
            ),
        ]
    )
    session.commit()
    user = _make_user(session, "sangat-export@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, permitted_centre.id)
    authz_client.set_user(user)

    response = authz_client.get(f"{API}/export")

    assert response.status_code == 200
    assert "2020-01-01" in response.text
    assert "2020-01-02" not in response.text
