"""Database and service checks for cross-centre seva assignments."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pytest
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from app.models.centre import Centre
from app.models.sangat import Sangat
from app.models.seva import Seva, SevaRole, SevaStatus
from app.models.seva_area import Event, EventType, SevaArea
from app.models.sevadar import Sevadar
from app.services.seva_service import SevaUpdateBody, update_seva

pytestmark = [pytest.mark.integration, pytest.mark.regression]


@dataclass(frozen=True)
class _World:
    centre_a: Centre
    centre_b: Centre
    event_a: Event
    event_b: Event
    area_a: SevaArea
    area_b: SevaArea
    sangat_a: Sangat
    sangat_b: Sangat
    sevadar_a: Sevadar
    sevadar_b: Sevadar


def _world(session: Session) -> _World:
    centre_a = Centre(name="Centre A", code="ASSIGN-A")
    centre_b = Centre(name="Centre B", code="ASSIGN-B")
    type_a = EventType(code="ASSIGN-A", name="Assignment A")
    type_b = EventType(code="ASSIGN-B", name="Assignment B")
    area_a = SevaArea(event_type_id=type_a.id, name="Area A", code="ASSIGN.AREA.A", depth=2)
    area_b = SevaArea(event_type_id=type_b.id, name="Area B", code="ASSIGN.AREA.B", depth=2)
    session.add_all([centre_a, centre_b, type_a, type_b, area_a, area_b])
    session.commit()

    event_a = Event(centre_id=centre_a.id, event_type_id=type_a.id, name="Event A", is_active=True)
    event_b = Event(centre_id=centre_b.id, event_type_id=type_b.id, name="Event B", is_active=True)
    sangat_a = Sangat(centre_id=centre_a.id, first_name="Person A")
    sangat_b = Sangat(centre_id=centre_b.id, first_name="Person B")
    session.add_all([event_a, event_b, sangat_a, sangat_b])
    session.commit()

    sevadar_a = Sevadar(sangat_id=sangat_a.id)
    sevadar_b = Sevadar(sangat_id=sangat_b.id)
    session.add_all([sevadar_a, sevadar_b])
    session.commit()
    return _World(
        centre_a=centre_a,
        centre_b=centre_b,
        event_a=event_a,
        event_b=event_b,
        area_a=area_a,
        area_b=area_b,
        sangat_a=sangat_a,
        sangat_b=sangat_b,
        sevadar_a=sevadar_a,
        sevadar_b=sevadar_b,
    )


def _valid_assignment(world: _World) -> Seva:
    return Seva(
        sevadar_id=world.sevadar_a.id,
        event_id=world.event_a.id,
        seva_area_id=world.area_a.id,
        role=SevaRole.SEVADAR,
        status=SevaStatus.ACTIVE,
        start_date=date(2026, 8, 1),
    )


def test_database_rejects_cross_centre_assignment(migrated_session: Session) -> None:
    world = _world(migrated_session)
    row = Seva(
        sevadar_id=world.sevadar_b.id,
        event_id=world.event_a.id,
        seva_area_id=world.area_a.id,
    )
    migrated_session.add(row)
    with pytest.raises(IntegrityError, match="centre and event type must match"):
        migrated_session.commit()
    migrated_session.rollback()


def test_database_rejects_event_type_mismatch(migrated_session: Session) -> None:
    world = _world(migrated_session)
    row = Seva(
        sevadar_id=world.sevadar_a.id,
        event_id=world.event_a.id,
        seva_area_id=world.area_b.id,
    )
    migrated_session.add(row)
    with pytest.raises(IntegrityError, match="centre and event type must match"):
        migrated_session.commit()
    migrated_session.rollback()


def test_event_centre_cannot_change_with_assignment(migrated_session: Session) -> None:
    world = _world(migrated_session)
    row = _valid_assignment(world)
    migrated_session.add(row)
    migrated_session.commit()

    with pytest.raises(IntegrityError, match="event change would invalidate"):
        migrated_session.execute(
            text("UPDATE event SET centre_id = :centre_id WHERE id = :event_id"),
            {"centre_id": world.centre_b.id, "event_id": world.event_a.id},
        )
        migrated_session.commit()
    migrated_session.rollback()


def test_sangat_centre_cannot_change_with_assignment(migrated_session: Session) -> None:
    world = _world(migrated_session)
    row = _valid_assignment(world)
    migrated_session.add(row)
    migrated_session.commit()

    with pytest.raises(IntegrityError, match="centre change would invalidate"):
        migrated_session.execute(
            text("UPDATE sangat SET centre_id = :centre_id WHERE id = :sangat_id"),
            {"centre_id": world.centre_b.id, "sangat_id": world.sangat_a.id},
        )
        migrated_session.commit()
    migrated_session.rollback()


def test_service_rejects_event_type_mismatch_on_area_update(migrated_session: Session) -> None:
    world = _world(migrated_session)
    row = _valid_assignment(world)
    migrated_session.add(row)
    migrated_session.commit()

    with pytest.raises(HTTPException) as error:
        update_seva(
            migrated_session,
            row.id,
            SevaUpdateBody(seva_area_id=world.area_b.id),
            current_user_id="actor",
        )

    assert error.value.status_code == 422
    migrated_session.rollback()
    migrated_session.refresh(row)
    assert row.seva_area_id == world.area_a.id
