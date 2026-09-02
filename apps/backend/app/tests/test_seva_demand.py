"""Plan 25 Package 1 — seva_demand CRUD (Decision 029)."""

from __future__ import annotations

import pytest
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.centre import Centre, CentreType
from app.models.role_enum import Role
from app.models.seva_area import Event, EventType, SevaArea
from app.models.seva_demand import SevaDemand
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole

API = "/api/v1/seva-demand"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _make_user(session: Session, email: str = "demand@sims.org.au") -> User:
    user = User(username=email.split("@", 1)[0], email=email)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _assign(session: Session, user: User, role: Role, *, centre_id: str | None = None) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).first()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def _make_centre(
    session: Session,
    code: str,
    name: str,
    *,
    centre_type: CentreType = CentreType.PARENT,
    parent_centre_id: str | None = None,
) -> Centre:
    centre = Centre(
        name=name,
        code=code,
        centre_type=centre_type,
        parent_centre_id=parent_centre_id,
    )
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _taxonomy(
    session: Session,
    *,
    suffix: str,
    parent_centre_id: str,
    event_type_code: str | None = None,
    leaf_name: str = "Kitchen",
    leaf_code: str | None = None,
) -> tuple[EventType, SevaArea]:
    et = EventType(
        code=event_type_code or f"ET-{suffix}",
        name=f"Event type {suffix}",
    )
    category = SevaArea(
        parent_centre_id=parent_centre_id,
        event_type_id=et.id,
        name=f"Category {suffix}",
        code=f"CAT.{suffix}",
        depth=0,
    )
    area = SevaArea(
        parent_centre_id=parent_centre_id,
        event_type_id=et.id,
        parent_id=category.id,
        name=f"Area {suffix}",
        code=f"AREA.{suffix}",
        depth=1,
    )
    leaf = SevaArea(
        parent_centre_id=parent_centre_id,
        event_type_id=et.id,
        parent_id=area.id,
        name=leaf_name,
        code=leaf_code or f"LEAF.{suffix}",
        depth=2,
    )
    session.add(et)
    session.add(category)
    session.add(area)
    session.add(leaf)
    session.commit()
    session.refresh(et)
    session.refresh(leaf)
    # Fix FK ids — EventType/SevaArea get ids on add via default_factory, but
    # category/area need et.id at construction time which we set above.
    return et, leaf


def _make_event(
    session: Session,
    *,
    centre_id: str,
    event_type_id: str,
    name: str,
) -> Event:
    event = Event(
        centre_id=centre_id,
        event_type_id=event_type_id,
        name=name,
        is_active=True,
    )
    session.add(event)
    session.commit()
    session.refresh(event)
    return event


def _fixture_pair(session: Session, suffix: str = "A") -> tuple[Centre, Event, SevaArea, User]:
    centre = _make_centre(session, f"C{suffix}", f"Centre {suffix}")
    et, leaf = _taxonomy(session, suffix=suffix, parent_centre_id=centre.id)
    event = _make_event(session, centre_id=centre.id, event_type_id=et.id, name=f"Event {suffix}")
    user = _make_user(session, email=f"admin{suffix.lower()}@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre_id=centre.id)
    return centre, event, leaf, user


def test_create_zero_count_accepted(authz_client, session: Session) -> None:
    _centre, event, leaf, user = _fixture_pair(session, "Z")
    authz_client.set_user(user)
    resp = authz_client.post(
        API,
        json={
            "event_id": event.id,
            "seva_area_id": leaf.id,
            "required_count": 0,
            "notes": "none needed",
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["required_count"] == 0
    assert body["centre_id"] == _centre.id


def test_negative_count_rejected(authz_client, session: Session) -> None:
    _centre, event, leaf, user = _fixture_pair(session, "N")
    authz_client.set_user(user)
    resp = authz_client.post(
        API,
        json={"event_id": event.id, "seva_area_id": leaf.id, "required_count": -1},
    )
    assert resp.status_code == 422


def test_inactive_event_rejected(authz_client, session: Session) -> None:
    _centre, event, leaf, user = _fixture_pair(session, "IA")
    event.is_active = False
    session.add(event)
    session.commit()
    authz_client.set_user(user)
    resp = authz_client.post(
        API,
        json={"event_id": event.id, "seva_area_id": leaf.id, "required_count": 1},
    )
    assert resp.status_code == 422
    assert "inactive" in resp.json()["detail"]


def test_duplicate_active_rejected(authz_client, session: Session) -> None:
    _centre, event, leaf, user = _fixture_pair(session, "D")
    authz_client.set_user(user)
    payload = {"event_id": event.id, "seva_area_id": leaf.id, "required_count": 3}
    assert authz_client.post(API, json=payload).status_code == 201
    dup = authz_client.post(API, json=payload)
    assert dup.status_code == 409


def test_terminal_depth1_area_accepted(authz_client, session: Session) -> None:
    """Two-level taxonomy: depth-1 with no children is an assignable leaf (matches seva)."""
    centre = _make_centre(session, "TD1", "Terminal D1")
    et = EventType(code="ET-TD1", name="Type TD1")
    category = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=et.id,
        name="Cat TD1",
        code="CAT.TD1",
        depth=0,
    )
    area = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=et.id,
        parent_id=category.id,
        name="Kitchen",
        code="AREA.TD1.KITCHEN",
        depth=1,
    )
    session.add(et)
    session.add(category)
    session.add(area)
    session.commit()
    session.refresh(et)
    session.refresh(area)
    event = _make_event(session, centre_id=centre.id, event_type_id=et.id, name="Event TD1")
    user = _make_user(session, email="td1@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre_id=centre.id)
    authz_client.set_user(user)
    resp = authz_client.post(
        API,
        json={"event_id": event.id, "seva_area_id": area.id, "required_count": 4},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["required_count"] == 4
    assert resp.json()["seva_area_id"] == area.id


def test_attendance_register_rejected(authz_client, session: Session) -> None:
    centre, event, _leaf, user = _fixture_pair(session, "AR")
    authz_client.set_user(user)
    et = session.get(EventType, event.event_type_id)
    assert et is not None
    atte = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=et.id,
        name="Attendance Register",
        code=f"REGS.ADMTN.ATTE.{centre.code}",
        depth=2,
    )
    session.add(atte)
    session.commit()
    session.refresh(atte)
    resp = authz_client.post(
        API,
        json={"event_id": event.id, "seva_area_id": atte.id, "required_count": 2},
    )
    assert resp.status_code == 422
    assert "Attendance" in resp.json()["detail"] or "ATTE" in resp.json()["detail"]


def test_event_type_mismatch_rejected(authz_client, session: Session) -> None:
    centre, event, _leaf, user = _fixture_pair(session, "M")
    authz_client.set_user(user)
    other_et, other_leaf = _taxonomy(
        session, suffix="M2", event_type_code="ET-M2", parent_centre_id=centre.id
    )
    assert other_et.id != event.event_type_id
    resp = authz_client.post(
        API,
        json={
            "event_id": event.id,
            "seva_area_id": other_leaf.id,
            "required_count": 1,
        },
    )
    assert resp.status_code == 422
    assert "event type" in resp.json()["detail"].lower()


def test_two_centre_isolation(authz_client, session: Session) -> None:
    centre_a, event_a, leaf_a, user_a = _fixture_pair(session, "X")
    centre_b, event_b, leaf_b, user_b = _fixture_pair(session, "Y")
    authz_client.set_user(user_a)
    created = authz_client.post(
        API,
        json={"event_id": event_a.id, "seva_area_id": leaf_a.id, "required_count": 4},
    )
    assert created.status_code == 201
    demand_id = created.json()["id"]

    authz_client.set_user(user_b)
    assert authz_client.get(f"{API}/{demand_id}").status_code == 403
    listed = authz_client.get(API)
    assert listed.status_code == 200
    assert all(row["centre_id"] != centre_a.id for row in listed.json())

    cross = authz_client.post(
        API,
        json={"event_id": event_a.id, "seva_area_id": leaf_a.id, "required_count": 1},
    )
    assert cross.status_code == 403

    # Control: user_b can create in own centre
    own = authz_client.post(
        API,
        json={"event_id": event_b.id, "seva_area_id": leaf_b.id, "required_count": 1},
    )
    assert own.status_code == 201


def test_parent_sees_satellite_demand(authz_client, session: Session) -> None:
    parent = _make_centre(session, "PAR", "Parent Centre")
    sat = _make_centre(
        session,
        "SAT",
        "Satellite Centre",
        centre_type=CentreType.SATELLITE,
        parent_centre_id=parent.id,
    )
    et, leaf = _taxonomy(session, suffix="PS", parent_centre_id=parent.id)
    event = _make_event(session, centre_id=sat.id, event_type_id=et.id, name="Sat Event")
    sat_admin = _make_user(session, email="sat@sims.org.au")
    _assign(session, sat_admin, Role.CENTRE_ADMIN, centre_id=sat.id)
    parent_admin = _make_user(session, email="par@sims.org.au")
    _assign(session, parent_admin, Role.CENTRE_ADMIN, centre_id=parent.id)

    authz_client.set_user(sat_admin)
    created = authz_client.post(
        API,
        json={"event_id": event.id, "seva_area_id": leaf.id, "required_count": 5},
    )
    assert created.status_code == 201

    authz_client.set_user(parent_admin)
    listed = authz_client.get(API)
    assert listed.status_code == 200
    assert any(row["id"] == created.json()["id"] for row in listed.json())


def test_soft_delete_excludes_and_allows_replacement(authz_client, session: Session) -> None:
    _centre, event, leaf, user = _fixture_pair(session, "S")
    authz_client.set_user(user)
    created = authz_client.post(
        API,
        json={"event_id": event.id, "seva_area_id": leaf.id, "required_count": 2},
    )
    assert created.status_code == 201
    demand_id = created.json()["id"]

    deleted = authz_client.delete(f"{API}/{demand_id}")
    assert deleted.status_code == 204

    assert authz_client.get(f"{API}/{demand_id}").status_code == 404
    listed = authz_client.get(API)
    assert all(row["id"] != demand_id for row in listed.json())

    row = session.get(SevaDemand, demand_id)
    assert row is not None
    assert row.deleted_at is not None

    replacement = authz_client.post(
        API,
        json={"event_id": event.id, "seva_area_id": leaf.id, "required_count": 7},
    )
    assert replacement.status_code == 201
    assert replacement.json()["required_count"] == 7
    assert replacement.json()["id"] != demand_id


def test_create_audit_event_written(authz_client, session: Session) -> None:
    _centre, event, leaf, user = _fixture_pair(session, "AU")
    authz_client.set_user(user)
    created = authz_client.post(
        API,
        json={"event_id": event.id, "seva_area_id": leaf.id, "required_count": 2},
    )
    assert created.status_code == 201
    demand_id = created.json()["id"]
    audits = session.exec(
        select(AuditLog).where(
            AuditLog.entity_type == "seva_demand",
            AuditLog.entity_id == demand_id,
            AuditLog.action == "seva_demand.create",
        )
    ).all()
    assert len(audits) == 1
