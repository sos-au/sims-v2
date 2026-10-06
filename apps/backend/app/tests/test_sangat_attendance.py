"""Sangat attendance API boundary and centre-scope contract."""

from __future__ import annotations

from datetime import date

import pytest
from sqlmodel import Session, select

from app.models.centre import Centre, CentreType
from app.models.role_enum import Role
from app.models.sangat_attendance import SangatAttendance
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
    permitted = _make_centre(session, "SANGAT-PERMITTED")
    denied = _make_centre(session, "SANGAT-DENIED")
    user = _make_user(session, "sangat-scope@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, permitted.id)
    authz_client.set_user(user)

    response = authz_client.post(
        API,
        json={"centre_id": denied.id, "attendance_date": "2020-01-01"},
    )

    assert response.status_code == 403


def test_parent_operator_can_record_satellite_attendance(authz_client, session: Session) -> None:
    parent = _make_centre(session, "SANGAT-PARENT")
    satellite = Centre(
        name="Sangat Satellite",
        code="SANGAT-SATELLITE",
        centre_type=CentreType.SATELLITE,
        parent_centre_id=parent.id,
    )
    session.add(satellite)
    session.commit()
    session.refresh(satellite)
    user = _make_user(session, "sangat-parent@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, parent.id)
    authz_client.set_user(user)

    response = authz_client.post(
        API,
        json={"centre_id": satellite.id, "attendance_date": "2020-01-01", "cars": 4},
    )

    assert response.status_code == 201
    assert response.json()["centre_id"] == satellite.id


def test_cross_centre_patch_is_denied(authz_client, session: Session) -> None:
    permitted = _make_centre(session, "SANGAT-PATCH-ALLOWED")
    denied = _make_centre(session, "SANGAT-PATCH-DENIED")
    entry = SangatAttendance(centre_id=denied.id, attendance_date=date(2020, 1, 1))
    session.add(entry)
    session.commit()
    user = _make_user(session, "sangat-patch-scope@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, permitted.id)
    authz_client.set_user(user)

    response = authz_client.patch(f"{API}/{entry.id}", json={"cars": 1})

    assert response.status_code == 403


def test_create_hides_unknown_centre_from_scoped_user(authz_client, session: Session) -> None:
    permitted = _make_centre(session, "SANGAT-HIDE-UNKNOWN")
    user = _make_user(session, "sangat-hide-unknown@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, permitted.id)
    authz_client.set_user(user)

    response = authz_client.post(
        API,
        json={"centre_id": "missing-centre", "attendance_date": "2020-01-01"},
    )

    assert response.status_code == 403


def test_create_rejects_future_attendance_date(authz_client, session: Session) -> None:
    centre = _make_centre(session, "SANGAT-FUTURE")
    user = _make_user(session, "sangat-future@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre.id)
    authz_client.set_user(user)

    response = authz_client.post(
        API,
        json={"centre_id": centre.id, "attendance_date": "2999-01-01"},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "Attendance date cannot be in the future"


def test_create_rejects_inactive_centre(authz_client, session: Session) -> None:
    centre = _make_centre(session, "SANGAT-INACTIVE")
    centre.is_active = False
    session.add(centre)
    session.commit()
    user = _make_user(session, "sangat-inactive@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre.id)
    authz_client.set_user(user)

    response = authz_client.post(
        API,
        json={"centre_id": centre.id, "attendance_date": "2020-01-01"},
    )

    assert response.status_code == 403


def test_list_limits_results_to_centres_with_attendance_read_permission(
    authz_client, session: Session
) -> None:
    permitted = _make_centre(session, "SANGAT-READ")
    denied = _make_centre(session, "SANGAT-NO-READ")
    permitted_entry = SangatAttendance(centre_id=permitted.id, attendance_date=date(2020, 1, 1))
    denied_entry = SangatAttendance(centre_id=denied.id, attendance_date=date(2020, 1, 1))
    session.add_all([permitted_entry, denied_entry])
    session.commit()
    user = _make_user(session, "sangat-read@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, permitted.id)
    authz_client.set_user(user)

    response = authz_client.get(API)

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [permitted_entry.id]


def test_export_limits_results_to_centres_with_attendance_export_permission(
    authz_client, session: Session
) -> None:
    permitted = _make_centre(session, "SANGAT-EXPORT")
    denied = _make_centre(session, "SANGAT-NO-EXPORT")
    session.add_all(
        [
            SangatAttendance(centre_id=permitted.id, attendance_date=date(2020, 1, 1), cars=11),
            SangatAttendance(centre_id=denied.id, attendance_date=date(2020, 1, 2), cars=22),
        ]
    )
    session.commit()
    user = _make_user(session, "sangat-export@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, permitted.id)
    authz_client.set_user(user)

    response = authz_client.get(f"{API}/export")

    assert response.status_code == 200
    assert "2020-01-01" in response.text
    assert "2020-01-02" not in response.text
    csv_headers = response.text.splitlines()[0].split(",")
    assert "Centre ID" not in csv_headers
    assert "Centre" in csv_headers
    assert "Centre SANGAT-EXPORT" in response.text
    assert permitted.id not in response.text


def test_export_hides_unknown_centre_from_scoped_user(authz_client, session: Session) -> None:
    permitted = _make_centre(session, "SANGAT-EXPORT-HIDE-UNKNOWN")
    user = _make_user(session, "sangat-export-hide-unknown@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, permitted.id)
    authz_client.set_user(user)

    response = authz_client.get(f"{API}/export", params={"centre_id": "missing-centre"})

    assert response.status_code == 403


def test_totals_count_life_talk_as_children(authz_client, session: Session) -> None:
    centre = _make_centre(session, "SANGAT-TOTALS")
    user = _make_user(session, "sangat-totals@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre.id)
    authz_client.set_user(user)

    response = authz_client.post(
        API,
        json={
            "centre_id": centre.id,
            "attendance_date": "2020-01-01",
            "adults_main_hall": 200,
            "adults_family_area": 40,
            "children_family_area": 15,
            "children_story_time": 8,
            "children_life_talk": 6,
        },
    )

    assert response.status_code == 201
    body = response.json()
    assert body["total_adults"] == 240
    assert body["total_children"] == 29
