"""Today's count routes: open counts, permission-gated breakdown (owner, 24 Dec 2026)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlmodel import Session, select

from app.core.time import centre_today, utc_now
from app.models.attendance import SevadarAttendance
from app.models.centre import Centre
from app.models.role_enum import Role, permission_id
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import RolePermission, User, UserCentreRole

pytestmark = pytest.mark.unit

COUNTS = "/api/v1/todays-count"
BREAKDOWN = "/api/v1/todays-count/breakdown"
CODE = "todays_count.breakdown"
SETUP_TEXT = (
    "Today's count is not available: this database's centre is not set. "
    "Ask the system administrator to set it."
)
SLOT_FIELDS = {
    "slot_start",
    "slot_end",
    "check_ins",
    "check_outs",
    "currently_on_site",
    "checked_in_so_far",
    "in_progress",
    "slot_start_zone",
    "slot_end_zone",
}


def _centre(session: Session, code: str) -> Centre:
    centre = Centre(name=f"Centre {code}", code=code, state="VIC")
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _checked_in(session: Session, centre: Centre) -> None:
    sangat = Sangat(centre_id=centre.id, first_name="Count", last_name="Route")
    session.add(sangat)
    session.flush()
    sevadar = Sevadar(sangat_id=sangat.id, status=SevadarStatus.ACTIVE)
    session.add(sevadar)
    session.flush()
    start = utc_now() - timedelta(minutes=5)
    session.add(
        SevadarAttendance(
            sevadar_id=sevadar.id,
            centre_id=centre.id,
            business_day=centre_today(session, centre.id),
            start_time=start,
            event_time=start,
        )
    )
    session.commit()


def _custom_user(session: Session, name: str, codes: tuple[str, ...], centre: Centre) -> User:
    user = User(username=name, email=f"{name}@example.invalid")
    role = RoleModel(
        name=f"CUSTOM_{name.upper()}",
        label=name,
        label_key=name,
        is_system=False,
        is_national=False,
        owner_centre_id=centre.id,
    )
    session.add_all([user, role])
    session.flush()
    for code in codes:
        session.add(RolePermission(role_id=role.id, permission_id=permission_id(code)))
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre.id))
    session.commit()
    return user


def _built_in_user(session: Session, name: str, role: Role, centre_id: str | None) -> User:
    user = User(username=name, email=f"{name}@example.invalid")
    session.add(user)
    session.flush()
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()
    return user


def test_counts_open_without_session(client, session, configure_database_centre) -> None:
    centre = _centre(session, "CNTA")
    configure_database_centre(session, centre.id)
    _checked_in(session, centre)

    response = client.get(COUNTS)

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"on_site_now", "checked_in_today", "as_of"}
    assert (body["on_site_now"], body["checked_in_today"]) == (1, 1)
    assert body["as_of"].endswith(("+10:00", "+11:00"))


def test_counts_open_with_stale_cookie(client, session, configure_database_centre) -> None:
    centre = _centre(session, "CNTB")
    configure_database_centre(session, centre.id)
    client.cookies.set("sims_session", "stale-session-token")

    assert client.get(COUNTS).status_code == 200


def test_counts_409_without_database_centre(client) -> None:
    response = client.get(COUNTS)

    assert response.status_code == 409
    assert response.json()["detail"] == SETUP_TEXT


def test_breakdown_needs_session(client, session, configure_database_centre) -> None:
    centre = _centre(session, "CNTC")
    configure_database_centre(session, centre.id)

    assert client.get(BREAKDOWN).status_code == 401


def test_breakdown_needs_code(authz_client, session) -> None:
    centre = _centre(session, "CNTD")
    authz_client.set_user(_custom_user(session, "nocount", ("attendance.read",), centre))

    assert authz_client.get(BREAKDOWN).status_code == 403


def test_breakdown_code_at_other_centre_refused(
    authz_client, session, configure_database_centre
) -> None:
    home = _centre(session, "CNTE")
    other = _centre(session, "CNTF")
    configure_database_centre(session, home.id)
    authz_client.set_user(_custom_user(session, "elsewhere", (CODE,), other))

    assert authz_client.get(BREAKDOWN).status_code == 403


def test_breakdown_returns_slots(authz_client, session) -> None:
    centre = _centre(session, "CNTG")
    authz_client.set_user(_custom_user(session, "counter", (CODE,), centre))
    _checked_in(session, centre)

    response = authz_client.get(BREAKDOWN)

    assert response.status_code == 200
    body = response.json()
    assert body["slot_minutes"] == 30
    assert (body["on_site_now"], body["checked_in_today"]) == (1, 1)
    assert body["as_of"].endswith(("+10:00", "+11:00"))
    assert body["slots"], body
    assert set(body["slots"][-1]) == SLOT_FIELDS
    assert body["slots"][-1]["in_progress"] is True
    assert body["slots"][-1]["checked_in_so_far"] == 1


def test_breakdown_hour_slots_and_bad_size(authz_client, session) -> None:
    centre = _centre(session, "CNTH")
    authz_client.set_user(_custom_user(session, "hourly", (CODE,), centre))

    hourly = authz_client.get(BREAKDOWN, params={"slot_minutes": 60})
    assert hourly.status_code == 200
    assert hourly.json()["slot_minutes"] == 60
    assert authz_client.get(BREAKDOWN, params={"slot_minutes": 15}).status_code == 422


def test_breakdown_409_without_database_centre(authz_client, session) -> None:
    national = _built_in_user(session, "nat-nocentre", Role.NATIONAL_ADMIN, None)
    authz_client.set_user(national)

    response = authz_client.get(BREAKDOWN)

    assert response.status_code == 409
    assert response.json()["detail"] == SETUP_TEXT


@pytest.mark.parametrize("role", [Role.CENTRE_ADMIN, Role.NATIONAL_ADMIN])
def test_admins_see_breakdown(authz_client, session, configure_database_centre, role) -> None:
    centre = _centre(session, "CNTI")
    configure_database_centre(session, centre.id)
    scope = None if role is Role.NATIONAL_ADMIN else centre.id
    authz_client.set_user(_built_in_user(session, f"admin-{role.value}", role, scope))

    assert authz_client.get(BREAKDOWN).status_code == 200


@pytest.mark.parametrize("role", [Role.VIEWER, Role.NATIONAL_VIEWER, Role.QR_CHECKIN])
def test_other_built_in_roles_refused(
    authz_client, session, configure_database_centre, role
) -> None:
    centre = _centre(session, "CNTJ")
    configure_database_centre(session, centre.id)
    scope = None if role is Role.NATIONAL_VIEWER else centre.id
    authz_client.set_user(_built_in_user(session, f"other-{role.value}", role, scope))

    assert authz_client.get(BREAKDOWN).status_code == 403
