"""Explicit Event on seva create (Spec 06 / Decision 025).

Routine assignment writes must not auto-select the first active event by name.
Create requires ``event_id``; event centre and event type must match the
sevadar centre and chosen leaf.
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.seva import Seva
from app.models.seva_area import Event, EventType, SevaArea
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole

API = "/api/v1/sevadars"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _make_user(session: Session, email: str = "seva-create@sims.org.au") -> User:
    user = User(username=email.split("@", 1)[0], email=email)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _assign(session: Session, user: User, role: Role, *, centre_id: str | None = None) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).first()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def _taxonomy(session: Session, *, suffix: str, centre_id: str) -> tuple[EventType, SevaArea]:
    et = EventType(code=f"ET-{suffix}", name=f"Type {suffix}")
    category = SevaArea(
        parent_centre_id=centre_id,
        event_type_id=et.id,
        name=f"Category {suffix}",
        code=f"CAT.{suffix}",
        depth=0,
    )
    area = SevaArea(
        parent_centre_id=centre_id,
        event_type_id=et.id,
        parent_id=category.id,
        name=f"Area {suffix}",
        code=f"AREA.{suffix}",
        depth=1,
    )
    leaf = SevaArea(
        parent_centre_id=centre_id,
        event_type_id=et.id,
        parent_id=area.id,
        name=f"Leaf {suffix}",
        code=f"LEAF.{suffix}",
        depth=2,
    )
    session.add_all([et, category, area, leaf])
    session.commit()
    session.refresh(et)
    session.refresh(leaf)
    return et, leaf


def _fixture(
    session: Session, suffix: str = "A", status: SevadarStatus = SevadarStatus.ACTIVE
) -> tuple[Centre, Event, SevaArea, Sevadar, User]:
    centre = Centre(name=f"Centre {suffix}", code=f"SC{suffix}")
    session.add(centre)
    session.commit()
    session.refresh(centre)

    et, leaf = _taxonomy(session, suffix=suffix, centre_id=centre.id)
    event = Event(centre_id=centre.id, event_type_id=et.id, name=f"Event {suffix}", is_active=True)
    sangat = Sangat(
        centre_id=centre.id,
        first_name=f"Person {suffix}",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    session.add_all([event, sangat])
    session.commit()
    session.refresh(event)
    session.refresh(sangat)

    sevadar = Sevadar(sangat_id=sangat.id, status=status)
    session.add(sevadar)
    session.commit()
    session.refresh(sevadar)

    user = _make_user(session, email=f"admin{suffix.lower()}@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre_id=centre.id)
    return centre, event, leaf, sevadar, user


def test_create_requires_event_id(authz_client, session: Session) -> None:
    _centre, _event, leaf, sevadar, user = _fixture(session, "REQ")
    authz_client.set_user(user)
    resp = authz_client.post(
        f"{API}/{sevadar.id}/seva",
        json={"seva_area_id": leaf.id, "role": "SEVADAR", "start_date": "2026-08-01"},
    )
    assert resp.status_code == 422


def test_create_stores_explicit_event_id(authz_client, session: Session) -> None:
    _centre, event, leaf, sevadar, user = _fixture(session, "EXP")
    authz_client.set_user(user)
    resp = authz_client.post(
        f"{API}/{sevadar.id}/seva",
        json={
            "event_id": event.id,
            "seva_area_id": leaf.id,
            "role": "SEVADAR",
            "start_date": "2026-08-01",
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["event_id"] == event.id
    assert body["event_name"] == event.name
    assert body["seva_area_id"] == leaf.id

    row = session.get(Seva, body["id"])
    assert row is not None
    assert row.event_id == event.id


def test_create_does_not_auto_pick_first_event_by_name(authz_client, session: Session) -> None:
    centre, event_a, leaf, sevadar, user = _fixture(session, "DUP")
    # Same type + centre; alphabetically earlier name would win under old auto-resolve.
    event_z = Event(
        centre_id=centre.id,
        event_type_id=event_a.event_type_id,
        name="AAA Early Event",
        is_active=True,
    )
    session.add(event_z)
    session.commit()
    session.refresh(event_z)

    authz_client.set_user(user)
    resp = authz_client.post(
        f"{API}/{sevadar.id}/seva",
        json={
            "event_id": event_a.id,
            "seva_area_id": leaf.id,
            "role": "CONVENOR",
            "start_date": "2026-08-10",
        },
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["event_id"] == event_a.id
    assert resp.json()["event_id"] != event_z.id


def test_create_rejects_event_type_mismatch(authz_client, session: Session) -> None:
    centre, event, leaf, sevadar, user = _fixture(session, "MIS")
    other_et, _other_leaf = _taxonomy(session, suffix="MIS2", centre_id=centre.id)
    other_event = Event(
        centre_id=centre.id, event_type_id=other_et.id, name="Other type", is_active=True
    )
    session.add(other_event)
    session.commit()
    session.refresh(other_event)

    authz_client.set_user(user)
    resp = authz_client.post(
        f"{API}/{sevadar.id}/seva",
        json={
            "event_id": other_event.id,
            "seva_area_id": leaf.id,
            "role": "SEVADAR",
            "start_date": "2026-08-01",
        },
    )
    assert resp.status_code == 422
    assert "event type" in resp.json()["detail"].lower()


def test_create_rejects_inactive_event(authz_client, session: Session) -> None:
    _centre, event, leaf, sevadar, user = _fixture(session, "INA")
    event.is_active = False
    session.add(event)
    session.commit()

    authz_client.set_user(user)
    resp = authz_client.post(
        f"{API}/{sevadar.id}/seva",
        json={
            "event_id": event.id,
            "seva_area_id": leaf.id,
            "role": "SEVADAR",
            "start_date": "2026-08-01",
        },
    )
    assert resp.status_code == 422
    assert "inactive" in resp.json()["detail"].lower()


def test_create_rejects_event_at_other_centre(authz_client, session: Session) -> None:
    _centre, _event, leaf, sevadar, user = _fixture(session, "CTR")
    other = Centre(name="Other Centre", code="SCOTHER")
    session.add(other)
    session.commit()
    session.refresh(other)
    foreign = Event(
        centre_id=other.id,
        event_type_id=leaf.event_type_id,
        name="Foreign event",
        is_active=True,
    )
    session.add(foreign)
    session.commit()
    session.refresh(foreign)

    authz_client.set_user(user)
    resp = authz_client.post(
        f"{API}/{sevadar.id}/seva",
        json={
            "event_id": foreign.id,
            "seva_area_id": leaf.id,
            "role": "SEVADAR",
            "start_date": str(date(2026, 8, 1)),
        },
    )
    assert resp.status_code == 422
    detail = resp.json()["detail"].lower()
    assert "centre" in detail or "event" in detail


def test_create_rejects_pipeline_sevadar(authz_client, session: Session) -> None:
    _centre, event, leaf, sevadar, user = _fixture(session, "PIPE", status=SevadarStatus.PIPELINE)
    authz_client.set_user(user)
    resp = authz_client.post(
        f"{API}/{sevadar.id}/seva",
        json={"event_id": event.id, "seva_area_id": leaf.id, "role": "SEVADAR"},
    )
    assert resp.status_code == 422
    assert "Active Sevadar" in resp.json()["detail"]
