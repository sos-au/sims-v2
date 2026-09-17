"""Operational placement + attendance/QR/seva at peer centres."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.models.attendance import AttendanceSource, SevadarAttendance
from app.models.centre import Centre
from app.models.operational_placement import PlacementCreate
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.seva import Seva, SevaRole, SevaStatus
from app.models.seva_area import Event, EventType, SevaArea
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services import operational_placement as placement_service
from app.services.qr_credentials import issue_qr_credential, resolve_qr_credential
from app.services.seva_service import SevaCreateBody, create_seva_for_sevadar
from app.services.sevadar_centre import sevadar_may_operate_at

pytestmark = [pytest.mark.regression]


@dataclass(frozen=True)
class _World:
    centre_a: Centre
    centre_b: Centre
    event_a: Event
    event_b: Event
    area_a: SevaArea
    area_b: SevaArea
    sangat_a: Sangat
    sevadar_a: Sevadar


def _world(session: Session) -> _World:
    centre_a = Centre(name="Home Centre", code="PLC-A", state="VIC")
    centre_b = Centre(name="Ops Centre", code="PLC-B", state="NSW")
    type_a = EventType(code="PLC-A", name="Placement A")
    type_b = EventType(code="PLC-B", name="Placement B")
    session.add_all([centre_a, centre_b, type_a, type_b])
    session.commit()

    cat_a = SevaArea(
        parent_centre_id=centre_a.id,
        event_type_id=type_a.id,
        name="Cat A",
        code="PLC.CAT.A",
        depth=0,
    )
    cat_b = SevaArea(
        parent_centre_id=centre_b.id,
        event_type_id=type_b.id,
        name="Cat B",
        code="PLC.CAT.B",
        depth=0,
    )
    session.add_all([cat_a, cat_b])
    session.commit()
    mid_a = SevaArea(
        parent_centre_id=centre_a.id,
        event_type_id=type_a.id,
        name="Mid A",
        code="PLC.MID.A",
        depth=1,
        parent_id=cat_a.id,
    )
    mid_b = SevaArea(
        parent_centre_id=centre_b.id,
        event_type_id=type_b.id,
        name="Mid B",
        code="PLC.MID.B",
        depth=1,
        parent_id=cat_b.id,
    )
    session.add_all([mid_a, mid_b])
    session.commit()
    area_a = SevaArea(
        parent_centre_id=centre_a.id,
        event_type_id=type_a.id,
        name="Area A",
        code="PLC.AREA.A",
        depth=2,
        parent_id=mid_a.id,
    )
    area_b = SevaArea(
        parent_centre_id=centre_b.id,
        event_type_id=type_b.id,
        name="Area B",
        code="PLC.AREA.B",
        depth=2,
        parent_id=mid_b.id,
    )
    session.add_all([area_a, area_b])
    session.commit()

    event_a = Event(centre_id=centre_a.id, event_type_id=type_a.id, name="Event A", is_active=True)
    event_b = Event(centre_id=centre_b.id, event_type_id=type_b.id, name="Event B", is_active=True)
    sangat_a = Sangat(
        centre_id=centre_a.id,
        first_name="Guest",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    session.add_all([event_a, event_b, sangat_a])
    session.commit()

    sevadar_a = Sevadar(sangat_id=sangat_a.id, status=SevadarStatus.ACTIVE)
    session.add(sevadar_a)
    session.commit()
    return _World(
        centre_a=centre_a,
        centre_b=centre_b,
        event_a=event_a,
        event_b=event_b,
        area_a=area_a,
        area_b=area_b,
        sangat_a=sangat_a,
        sevadar_a=sevadar_a,
    )


def _actor(session: Session, *centre_ids: str) -> User:
    from app.models.base import new_uuid

    user = User(username=f"plc-actor-{new_uuid()[:8]}", email="plc@example.invalid")
    session.add(user)
    session.commit()
    _assign_admin(session, user, *centre_ids)
    return user


def _place(session: Session, world: _World, actor_id: str | None = None) -> str:
    actor = actor_id or _actor(session, world.centre_a.id, world.centre_b.id).id
    rec = placement_service.create_placement(
        session,
        sevadar_id=world.sevadar_a.id,
        body=PlacementCreate(centre_id=world.centre_b.id, reason="tour support"),
        actor_id=actor,
    )
    return rec.id


def _assign_admin(session: Session, user: User, *centre_ids: str) -> None:
    role_row = session.exec(
        select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)
    ).one()
    for centre_id in centre_ids:
        session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


@pytest.mark.integration
def test_may_operate_requires_placement(migrated_session: Session) -> None:
    world = _world(migrated_session)
    assert sevadar_may_operate_at(
        migrated_session, sevadar_id=world.sevadar_a.id, centre_id=world.centre_a.id
    )
    assert not sevadar_may_operate_at(
        migrated_session, sevadar_id=world.sevadar_a.id, centre_id=world.centre_b.id
    )
    _place(migrated_session, world)
    assert sevadar_may_operate_at(
        migrated_session, sevadar_id=world.sevadar_a.id, centre_id=world.centre_b.id
    )


def _assign_national_admin(session: Session, user: User) -> None:
    role_row = session.exec(
        select(RoleModel).where(RoleModel.name == Role.NATIONAL_ADMIN.value)
    ).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=None))
    session.commit()


@pytest.mark.unit
@pytest.mark.authorisation_unit
def test_home_admin_cannot_create_peer_placement(authz_client, session: Session) -> None:
    world = _world(session)
    user = User(username="home-only-placement", email="home-only@example.invalid")
    session.add(user)
    session.commit()
    _assign_admin(session, user, world.centre_a.id)
    authz_client.set_user(user)

    eligible = authz_client.get(
        f"/api/v1/sevadars/{world.sevadar_a.id}/placements/eligible-centres"
    )
    assert eligible.status_code == 403, eligible.text

    resp = authz_client.post(
        f"/api/v1/sevadars/{world.sevadar_a.id}/placements",
        json={"centre_id": world.centre_b.id, "reason": "guest seva"},
    )
    assert resp.status_code == 403, resp.text


@pytest.mark.unit
@pytest.mark.authorisation_unit
def test_national_admin_can_create_peer_placement(authz_client, session: Session) -> None:
    world = _world(session)
    user = User(username="national-placement", email="national@example.invalid")
    session.add(user)
    session.commit()
    _assign_national_admin(session, user)
    authz_client.set_user(user)

    eligible = authz_client.get(
        f"/api/v1/sevadars/{world.sevadar_a.id}/placements/eligible-centres"
    )
    assert eligible.status_code == 200, eligible.text
    assert any(row["id"] == world.centre_b.id for row in eligible.json())

    resp = authz_client.post(
        f"/api/v1/sevadars/{world.sevadar_a.id}/placements",
        json={"centre_id": world.centre_b.id, "reason": "guest seva"},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["centre_id"] == world.centre_b.id


@pytest.mark.unit
@pytest.mark.authorisation_unit
def test_placement_crud_and_duplicate_blocked(authz_client, session: Session) -> None:
    world = _world(session)
    user = User(username="place-admin", email="place@example.invalid")
    session.add(user)
    session.commit()
    _assign_national_admin(session, user)
    authz_client.set_user(user)

    resp = authz_client.post(
        f"/api/v1/sevadars/{world.sevadar_a.id}/placements",
        json={"centre_id": world.centre_b.id, "reason": "visit"},
    )
    assert resp.status_code == 201, resp.text
    placement_id = resp.json()["id"]

    listed = authz_client.get(f"/api/v1/sevadars/{world.sevadar_a.id}/placements")
    assert listed.status_code == 200
    assert len(listed.json()["items"]) == 1
    assert listed.json()["items"][0]["status"] == "ACTIVE"

    dup = authz_client.post(
        f"/api/v1/sevadars/{world.sevadar_a.id}/placements",
        json={"centre_id": world.centre_b.id},
    )
    assert dup.status_code == 409

    ended = authz_client.post(
        f"/api/v1/sevadars/{world.sevadar_a.id}/placements/{placement_id}/end"
    )
    assert ended.status_code == 200, ended.text
    assert ended.json()["status"] == "ENDED"


@pytest.mark.integration
def test_database_allows_seva_at_placement_centre(migrated_session: Session) -> None:
    world = _world(migrated_session)
    _place(migrated_session, world)
    row = Seva(
        sevadar_id=world.sevadar_a.id,
        event_id=world.event_b.id,
        seva_area_id=world.area_b.id,
        role=SevaRole.SEVADAR,
        status=SevaStatus.ACTIVE,
        start_date=date(2026, 8, 1),
    )
    migrated_session.add(row)
    migrated_session.commit()


@pytest.mark.integration
def test_database_still_rejects_cross_centre_without_placement(
    migrated_session: Session,
) -> None:
    world = _world(migrated_session)
    row = Seva(
        sevadar_id=world.sevadar_a.id,
        event_id=world.event_b.id,
        seva_area_id=world.area_b.id,
    )
    migrated_session.add(row)
    with pytest.raises(IntegrityError, match="centre and event type must match"):
        migrated_session.commit()
    migrated_session.rollback()


@pytest.mark.integration
def test_service_create_seva_at_placement(migrated_session: Session) -> None:
    world = _world(migrated_session)
    actor = _actor(migrated_session, world.centre_a.id, world.centre_b.id)
    _place(migrated_session, world, actor_id=actor.id)
    rec = create_seva_for_sevadar(
        migrated_session,
        world.sevadar_a.id,
        SevaCreateBody(
            event_id=world.event_b.id,
            seva_area_id=world.area_b.id,
            role="SEVADAR",
            start_date=date(2026, 8, 1),
        ),
        current_user_id=actor.id,
    )
    assert rec.event_id == world.event_b.id


@pytest.mark.integration
def test_service_create_seva_without_placement_forbidden(migrated_session: Session) -> None:
    world = _world(migrated_session)
    actor = _actor(migrated_session, world.centre_a.id, world.centre_b.id)
    with pytest.raises(HTTPException) as exc:
        create_seva_for_sevadar(
            migrated_session,
            world.sevadar_a.id,
            SevaCreateBody(
                event_id=world.event_b.id,
                seva_area_id=world.area_b.id,
                role="SEVADAR",
                start_date=date(2026, 8, 1),
            ),
            current_user_id=actor.id,
        )
    assert exc.value.status_code == 422


@pytest.mark.integration
def test_qr_resolve_at_placement_centre(migrated_session: Session) -> None:
    world = _world(migrated_session)
    actor = _actor(migrated_session, world.centre_a.id, world.centre_b.id)
    issued = issue_qr_credential(
        migrated_session,
        sevadar_id=world.sevadar_a.id,
        centre_id=world.centre_a.id,
        actor_id=actor.id,
    )
    migrated_session.commit()
    token = issued.token
    assert resolve_qr_credential(migrated_session, token=token, centre_id=world.centre_b.id) is None
    _place(migrated_session, world, actor_id=actor.id)
    cred = resolve_qr_credential(migrated_session, token=token, centre_id=world.centre_b.id)
    assert cred is not None
    assert cred.sevadar_id == world.sevadar_a.id
    assert cred.centre_id == world.centre_a.id


@pytest.mark.unit
@pytest.mark.authorisation_unit
def test_attendance_record_stores_ops_centre(authz_client, session: Session) -> None:
    world = _world(session)
    user = User(username="att-place", email="att-place@example.invalid")
    session.add(user)
    session.commit()
    _assign_admin(session, user, world.centre_a.id, world.centre_b.id)
    _place(session, world, actor_id=user.id)
    authz_client.set_user(user)

    resp = authz_client.post(
        f"/api/v1/sevadars/{world.sevadar_a.id}/attendance",
        json={"centre_id": world.centre_b.id},
    )
    assert resp.status_code == 201, resp.text
    row = session.get(SevadarAttendance, resp.json()["id"])
    assert row is not None
    assert row.centre_id == world.centre_b.id
    assert row.source == AttendanceSource.MANUAL
