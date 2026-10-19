"""PAR-010 event administration API and centre-scope contract."""

from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError
from sqlmodel import Session, select

from app.api.routes.events import EVENT_LIST_PERMISSIONS
from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.seva_area import Event, EventType, EventTypeUpdate, SevaArea
from app.models.seva_demand import SevaDemand
from app.models.user import Permission, RolePermission, User, UserCentreRole
from app.models.user import Role as RoleModel

API = "/api/v1/events"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _make_user(session: Session, email: str) -> User:
    user = User(username=email.split("@", 1)[0], email=email)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _assign(session: Session, user: User, role: Role, centre_id: str | None) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def _assign_custom(
    session: Session,
    user: User,
    permission_codes: tuple[str, ...],
    centre_id: str | None,
) -> None:
    """Assign a custom role: national when *centre_id* is None, else owned by it."""
    role = RoleModel(
        name=f"CUSTOM_{user.username.upper()}",
        label=f"Custom {user.username}",
        label_key=f"custom {user.username}".casefold(),
        description="Test custom role.",
        is_system=False,
        is_national=centre_id is None,
        owner_centre_id=centre_id,
    )
    session.add(role)
    session.flush()
    for code in permission_codes:
        permission = session.exec(select(Permission).where(Permission.code == code)).one()
        session.add(RolePermission(role_id=role.id, permission_id=permission.id))
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre_id))
    session.commit()


def _make_centre(session: Session, code: str) -> Centre:
    centre = Centre(name=f"Centre {code}", code=code)
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _make_event_type(session: Session, code: str, *, is_active: bool = True) -> EventType:
    event_type = EventType(code=code, name=f"Event type {code}", is_active=is_active)
    session.add(event_type)
    session.commit()
    session.refresh(event_type)
    return event_type


def _make_event(session: Session, centre_id: str, event_type_id: str, name: str) -> Event:
    event = Event(
        centre_id=centre_id,
        event_type_id=event_type_id,
        name=name,
        start_date=date(2026, 8, 1),
    )
    session.add(event)
    session.commit()
    session.refresh(event)
    return event


def test_event_type_update_rejects_code_mutation() -> None:
    with pytest.raises(ValidationError):
        EventTypeUpdate(code="MUTATED")


def test_event_type_create_generates_an_internal_reference(authz_client, session: Session) -> None:
    user = _make_user(session, "event-type-admin@sims.org.au")
    _assign(session, user, Role.NATIONAL_ADMIN, None)
    authz_client.set_user(user)

    created = authz_client.post(f"{API}/event-types", json={"name": "Master Tour"})

    assert created.status_code == 201, created.text
    body = created.json()
    assert body["code"] == "master_tour"
    assert body["name"] == "Master Tour"


def test_event_create_update_deactivate_and_history(authz_client, session: Session) -> None:
    centre = _make_centre(session, "EVT")
    event_type = _make_event_type(session, "EVT-CRUD")
    user = _make_user(session, "event-admin@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre.id)
    authz_client.set_user(user)

    created = authz_client.post(
        API,
        json={
            "centre_id": centre.id,
            "event_type_id": event_type.id,
            "name": "Spring service",
            "start_date": "2026-09-01",
            "end_date": "2026-09-03",
            "notes": "Main hall",
        },
    )
    assert created.status_code == 201, created.text
    event_id = created.json()["id"]
    assert created.json()["is_active"] is True

    listed = authz_client.get(API, params={"centre_id": centre.id})
    assert listed.status_code == 200
    assert [row["id"] for row in listed.json()] == [event_id]

    null_name = authz_client.patch(f"{API}/{event_id}", json={"name": None})
    assert null_name.status_code == 422

    replacement_type = _make_event_type(session, "EVT-CRUD-REPLACEMENT")
    area = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event_type.id,
        name="Spring area",
        code="EVT.CRUD.AREA",
        depth=0,
    )
    session.add(area)
    session.commit()
    session.add(SevaDemand(event_id=event_id, seva_area_id=area.id, required_count=1))
    session.commit()
    type_change = authz_client.patch(
        f"{API}/{event_id}",
        json={"event_type_id": replacement_type.id},
    )
    assert type_change.status_code == 409

    updated = authz_client.patch(
        f"{API}/{event_id}",
        json={"name": "Spring service updated", "start_date": "2026-09-02"},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["name"] == "Spring service updated"
    assert updated.json()["start_date"] == "2026-09-02"

    deactivated = authz_client.patch(f"{API}/{event_id}", json={"is_active": False})
    assert deactivated.status_code == 200
    assert deactivated.json()["is_active"] is False
    assert authz_client.get(API, params={"centre_id": centre.id}).json() == []
    history = authz_client.get(
        API,
        params={"centre_id": centre.id, "include_inactive": True},
    )
    assert history.status_code == 200
    assert history.json()[0]["id"] == event_id


def test_event_dates_and_active_event_type_are_validated(authz_client, session: Session) -> None:
    centre = _make_centre(session, "EVT-DATE")
    active_type = _make_event_type(session, "EVT-DATE-TYPE")
    inactive_type = _make_event_type(session, "EVT-INACTIVE", is_active=False)
    user = _make_user(session, "event-validation@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre.id)
    authz_client.set_user(user)

    reversed_dates = authz_client.post(
        API,
        json={
            "centre_id": centre.id,
            "event_type_id": active_type.id,
            "name": "Invalid dates",
            "start_date": "2026-09-03",
            "end_date": "2026-09-01",
        },
    )
    assert reversed_dates.status_code == 422

    inactive = authz_client.post(
        API,
        json={
            "centre_id": centre.id,
            "event_type_id": inactive_type.id,
            "name": "Invalid type",
        },
    )
    assert inactive.status_code == 422


def test_event_list_excludes_inactive_event_type(authz_client, session: Session) -> None:
    centre = _make_centre(session, "EVT-INACTIVE-TYPE")
    event_type = _make_event_type(session, "regular_seva", is_active=False)
    _make_event(session, centre.id, event_type.id, "Inactive regular event")
    user = _make_user(session, "event-inactive-type@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre.id)
    authz_client.set_user(user)

    response = authz_client.get(
        API,
        params={"centre_id": centre.id, "event_type": event_type.code},
    )

    assert response.status_code == 200
    assert response.json() == []

    history = authz_client.get(
        API,
        params={
            "centre_id": centre.id,
            "event_type": event_type.code,
            "include_inactive": True,
        },
    )

    assert history.status_code == 200
    assert [row["name"] for row in history.json()] == ["Inactive regular event"]


def test_event_list_limits_attendance_eligible_events(authz_client, session: Session) -> None:
    centre = _make_centre(session, "EVT-ATTENDANCE-ELIGIBLE")
    event_type = _make_event_type(session, "regular_seva")
    satsang = _make_event(session, centre.id, event_type.id, "Regular Satsang")
    _make_event(session, centre.id, event_type.id, "Regular Seva")
    user = _make_user(session, "event-attendance-eligible@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre.id)
    authz_client.set_user(user)

    response = authz_client.get(
        API,
        params={"centre_id": centre.id, "attendance_eligible": True},
    )

    assert response.status_code == 200
    assert [row["id"] for row in response.json()] == [satsang.id]


def test_event_isolation_and_read_only_role(authz_client, session: Session) -> None:
    centre_a = _make_centre(session, "EVT-A")
    centre_b = _make_centre(session, "EVT-B")
    event_type = _make_event_type(session, "EVT-SCOPE")
    event = _make_event(session, centre_a.id, event_type.id, "Centre A event")
    user_a = _make_user(session, "event-a@sims.org.au")
    user_b = _make_user(session, "event-b@sims.org.au")
    viewer = _make_user(session, "event-viewer@sims.org.au")
    _assign(session, user_a, Role.CENTRE_ADMIN, centre_a.id)
    _assign(session, user_b, Role.CENTRE_ADMIN, centre_b.id)
    _assign(session, viewer, Role.NATIONAL_VIEWER, None)

    authz_client.set_user(user_b)
    assert authz_client.get(API, params={"centre_id": centre_a.id}).status_code == 403
    assert authz_client.patch(f"{API}/{event.id}", json={"name": "No access"}).status_code == 403

    authz_client.set_user(viewer)
    assert authz_client.get(API, params={"centre_id": centre_a.id}).status_code == 200
    assert (
        authz_client.get(
            API, params={"centre_id": centre_a.id, "include_inactive": True}
        ).status_code
        == 200
    )
    assert (
        authz_client.post(
            API,
            json={
                "centre_id": centre_a.id,
                "event_type_id": event_type.id,
                "name": "Read only",
            },
        ).status_code
        == 403
    )


def test_coordinator_can_read_events_for_seva_workflows(authz_client, session: Session) -> None:
    centre = _make_centre(session, "EVT-SANGAT-ONLY")
    event_type = _make_event_type(session, "EVT-SANGAT-ONLY-TYPE")
    _make_event(session, centre.id, event_type.id, "Sangat-only event")
    user = _make_user(session, "event-coordinator@sims.org.au")
    _assign(session, user, Role.COORDINATOR, centre.id)
    authz_client.set_user(user)

    response = authz_client.get(API, params={"centre_id": centre.id})

    assert response.status_code == 200
    assert [row["name"] for row in response.json()] == ["Sangat-only event"]


@pytest.mark.parametrize(
    "page_permission", [p for p in EVENT_LIST_PERMISSIONS if p != "event.read"]
)
def test_national_page_permission_lists_events_without_event_read(
    authz_client, session: Session, page_permission: str
) -> None:
    """Issue 279: Allocation/Sevadar Attendance under "All" got 403 on the event list."""
    event_type = _make_event_type(session, "EVT-PAGE-NAT")
    for code in ("EVT-PN-A", "EVT-PN-B"):
        centre = _make_centre(session, code)
        _make_event(session, centre.id, event_type.id, f"{code} event")
    user = _make_user(session, "event-page-national@sims.org.au")
    _assign_custom(session, user, ("sangat.read", page_permission), None)
    authz_client.set_user(user)

    response = authz_client.get(API, params={"limit": 500})

    assert response.status_code == 200, response.text
    assert sorted(row["name"] for row in response.json()) == [
        "EVT-PN-A event",
        "EVT-PN-B event",
    ]


def test_centre_page_permission_lists_only_its_centres_events(
    authz_client, session: Session
) -> None:
    event_type = _make_event_type(session, "EVT-PAGE-CTR")
    own = _make_centre(session, "EVT-PC-OWN")
    other = _make_centre(session, "EVT-PC-OTHER")
    _make_event(session, own.id, event_type.id, "Own event")
    _make_event(session, other.id, event_type.id, "Other event")
    user = _make_user(session, "event-page-centre@sims.org.au")
    _assign_custom(session, user, ("seva_demand.read",), own.id)
    authz_client.set_user(user)

    response = authz_client.get(API, params={"limit": 500})

    assert response.status_code == 200, response.text
    assert [row["name"] for row in response.json()] == ["Own event"]
    assert authz_client.get(API, params={"centre_id": other.id}).status_code == 403


def test_event_list_forbidden_without_event_or_page_permission(
    authz_client, session: Session
) -> None:
    user = _make_user(session, "event-no-page@sims.org.au")
    _assign_custom(session, user, ("sangat.read",), None)
    authz_client.set_user(user)

    response = authz_client.get(API, params={"limit": 500})

    assert response.status_code == 403
    assert "event.read" in response.json()["detail"]


def test_coordinator_cannot_write_events(authz_client, session: Session) -> None:
    centre = _make_centre(session, "EVT-COORDINATOR-READ")
    event_type = _make_event_type(session, "EVT-COORDINATOR-READ-TYPE")
    user = _make_user(session, "event-coordinator-write@sims.org.au")
    _assign(session, user, Role.COORDINATOR, centre.id)
    authz_client.set_user(user)

    response = authz_client.post(
        API,
        json={"centre_id": centre.id, "event_type_id": event_type.id, "name": "Not allowed"},
    )

    assert response.status_code == 403


def test_coordinator_cannot_update_events(authz_client, session: Session) -> None:
    centre = _make_centre(session, "EVT-COORDINATOR-PATCH")
    event_type = _make_event_type(session, "EVT-COORDINATOR-PATCH-TYPE")
    event = _make_event(session, centre.id, event_type.id, "Protected event")
    user = _make_user(session, "event-coordinator-patch@sims.org.au")
    _assign(session, user, Role.COORDINATOR, centre.id)
    authz_client.set_user(user)

    response = authz_client.patch(f"{API}/{event.id}", json={"name": "Changed"})

    assert response.status_code == 403
    session.refresh(event)
    assert event.name == "Protected event"


def test_event_mutations_write_audit_evidence(authz_client, session: Session) -> None:
    centre = _make_centre(session, "EVT-AUDIT")
    event_type = _make_event_type(session, "EVT-AUDIT-TYPE")
    user = _make_user(session, "event-audit@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre.id)
    authz_client.set_user(user)

    created = authz_client.post(
        API,
        json={
            "centre_id": centre.id,
            "event_type_id": event_type.id,
            "name": "Audited event",
        },
    )
    assert created.status_code == 201
    event_id = created.json()["id"]
    updated = authz_client.patch(f"{API}/{event_id}", json={"is_active": False})
    assert updated.status_code == 200

    actions = session.exec(select(AuditLog.action).where(AuditLog.entity_type == "event")).all()
    assert actions == ["event.create", "event.update"]
