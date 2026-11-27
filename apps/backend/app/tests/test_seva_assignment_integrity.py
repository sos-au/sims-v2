"""Database and service checks for cross-centre seva assignments."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

import pytest
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.api.routes.sangat import SangatUpdate, SangatWaitlistPayload, update_sangat
from app.api.routes.sevadars import SevadarUpdate, update_sevadar
from app.models.attendance import AttendanceSource, SevadarAttendance
from app.models.centre import Centre
from app.models.sangat import GenderEnum, Sangat
from app.models.seva import Seva, SevaRole, SevaStatus
from app.models.seva_area import Event, EventType, SevaArea
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.models.waitlist import WaitlistType
from app.services.auth import EffectiveAccess
from app.services.seva_service import (
    SevaCreateBody,
    SevaUpdateBody,
    assert_no_active_seva_before_status_change,
    assert_no_open_attendance_before_status_change,
    assert_sevadar_active_for_seva,
    create_seva_for_sevadar,
    update_seva,
)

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
    area_a = SevaArea(
        parent_centre_id=centre_a.id,
        event_type_id=type_a.id,
        name="Area A",
        code="ASSIGN.AREA.A",
        depth=2,
    )
    area_b = SevaArea(
        parent_centre_id=centre_b.id,
        event_type_id=type_b.id,
        name="Area B",
        code="ASSIGN.AREA.B",
        depth=2,
    )
    session.add_all([centre_a, centre_b, type_a, type_b, area_a, area_b])
    session.commit()

    event_a = Event(centre_id=centre_a.id, event_type_id=type_a.id, name="Event A", is_active=True)
    event_b = Event(centre_id=centre_b.id, event_type_id=type_b.id, name="Event B", is_active=True)
    sangat_a = Sangat(
        centre_id=centre_a.id,
        first_name="Person A",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    sangat_b = Sangat(
        centre_id=centre_b.id,
        first_name="Person B",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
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


def test_active_seva_requires_active_sevadar(migrated_session: Session) -> None:
    world = _world(migrated_session)
    with pytest.raises(HTTPException) as error:
        assert_sevadar_active_for_seva(migrated_session, world.sevadar_a.id)
    assert error.value.status_code == 422
    assert "Active Sevadar" in error.value.detail


def test_active_seva_is_allowed_for_active_sevadar(migrated_session: Session) -> None:
    world = _world(migrated_session)
    world.sevadar_a.status = SevadarStatus.ACTIVE
    migrated_session.add(world.sevadar_a)
    migrated_session.commit()

    assert_sevadar_active_for_seva(migrated_session, world.sevadar_a.id)


def test_active_seva_cannot_be_created_for_pipeline_sevadar(
    migrated_session: Session,
) -> None:
    world = _world(migrated_session)
    with pytest.raises(HTTPException) as error:
        create_seva_for_sevadar(
            migrated_session,
            world.sevadar_a.id,
            SevaCreateBody(event_id=world.event_a.id, seva_area_id=world.area_a.id),
            current_user_id="actor",
        )
    assert error.value.status_code == 422
    assert "Active Sevadar" in error.value.detail


def test_sevadar_with_active_seva_cannot_be_demoted(migrated_session: Session) -> None:
    world = _world(migrated_session)
    world.sevadar_a.status = SevadarStatus.ACTIVE
    migrated_session.add(world.sevadar_a)
    migrated_session.add(_valid_assignment(world))
    migrated_session.commit()

    with pytest.raises(HTTPException) as error:
        assert_no_active_seva_before_status_change(
            migrated_session,
            world.sevadar_a.id,
            SevadarStatus.ON_BREAK,
        )
    assert error.value.status_code == 422
    assert "active Seva" in error.value.detail


def test_open_attendance_blocks_non_active_status(migrated_session: Session) -> None:
    world = _world(migrated_session)
    world.sevadar_a.status = SevadarStatus.ACTIVE
    migrated_session.add(world.sevadar_a)
    migrated_session.add(
        SevadarAttendance(
            sevadar_id=world.sevadar_a.id,
            centre_id=world.centre_a.id,
            start_time=datetime(2026, 8, 1, 9),
        )
    )
    migrated_session.commit()

    with pytest.raises(HTTPException) as error:
        assert_no_open_attendance_before_status_change(
            migrated_session,
            world.sevadar_a.id,
            SevadarStatus.CLOSED,
        )

    assert error.value.status_code == 422
    assert (
        error.value.detail
        == "This sevadar is checked in. Check the sevadar out before you change the status."
    )


def test_seva_activation_requires_active_sevadar(migrated_session: Session) -> None:
    world = _world(migrated_session)
    row = _valid_assignment(world)
    row.status = SevaStatus.INACTIVE
    migrated_session.add(row)
    migrated_session.commit()

    with pytest.raises(HTTPException) as error:
        update_seva(
            migrated_session,
            row.id,
            SevaUpdateBody(status=SevaStatus.ACTIVE.value),
            current_user_id="actor",
        )
    assert error.value.status_code == 422
    assert "Active Sevadar" in error.value.detail


def test_seva_request_roles_expose_approved_enum() -> None:
    create_role = SevaCreateBody.model_json_schema()["properties"]["role"]
    update_role = SevaUpdateBody.model_json_schema()["properties"]["role"]

    assert create_role["$ref"] == "#/$defs/SevaRole"
    assert update_role["anyOf"][0]["$ref"] == "#/$defs/SevaRole"


def test_route_rejects_sangat_centre_move_with_seva_assignment(
    migrated_session: Session,
) -> None:
    """A centre move the seva-scope trigger refuses must surface as a 409.

    The trigger is the authority here, so the route lets the UPDATE run and
    translates the abort rather than duplicating the eligibility rule.
    """
    world = _world(migrated_session)
    migrated_session.add(_valid_assignment(world))
    migrated_session.commit()

    actor = User(username="seva-scope-mover")
    migrated_session.add(actor)
    migrated_session.commit()

    with pytest.raises(HTTPException) as caught:
        update_sangat(
            db=migrated_session,
            current_user=actor,
            access=EffectiveAccess(
                national_permissions=frozenset({"sangat.write"}),
                centre_permissions={},
                role_names=(),
                is_national=True,
            ),
            sangat_id=world.sangat_a.id,
            body=SangatUpdate(centre_id=world.centre_b.id),
        )
    migrated_session.rollback()

    assert caught.value.status_code == 409
    assert "seva" in str(caught.value.detail).lower()

    unmoved = migrated_session.execute(
        text("SELECT centre_id FROM sangat WHERE id = :sid"), {"sid": world.sangat_a.id}
    ).first()
    assert unmoved is not None and unmoved[0] == world.centre_a.id


def test_route_moves_centre_while_the_edit_form_sends_a_waitlist_block(
    migrated_session: Session,
) -> None:
    """A move must not be re-validated against the centre just left.

    The edit screen always submits a waitlist block, so the downstream waitlist
    and family work runs on every save. Those helpers check the person's own
    ``centre_id``, which the move has already changed.
    """
    world = _world(migrated_session)
    actor = User(username="waitlist-mover")
    migrated_session.add(actor)
    migrated_session.add(WaitlistType(code="SATSANG", name="Satsang"))
    migrated_session.commit()
    national = migrated_session.exec(
        select(RoleModel).where(RoleModel.is_national == True)  # noqa: E712 - SQL boolean
    ).first()
    assert national is not None
    migrated_session.add(UserCentreRole(user_id=actor.id, role_id=national.id, centre_id=None))
    migrated_session.commit()

    sangat_id = world.sangat_a.id
    origin_id = world.centre_a.id
    destination_id = world.centre_b.id
    actor_id = actor.id

    # A real request session has never loaded this person through the ORM, so
    # the identity map must not mask a stale read of the centre just left.
    migrated_session.expunge_all()
    actor = migrated_session.get(User, actor_id)
    assert actor is not None

    update_sangat(
        db=migrated_session,
        current_user=actor,
        access=EffectiveAccess(
            national_permissions=frozenset({"sangat.write"}),
            centre_permissions={},
            role_names=(),
            is_national=True,
        ),
        sangat_id=sangat_id,
        body=SangatUpdate(
            centre_id=destination_id,
            waitlist=SangatWaitlistPayload(on_waitlist=False),
        ),
    )

    moved = migrated_session.execute(
        text("SELECT centre_id FROM sangat WHERE id = :sid"), {"sid": sangat_id}
    ).first()
    assert moved is not None and moved[0] == destination_id
    assert moved[0] != origin_id


def _close(session: Session, row: Seva, *, soft_delete: bool) -> None:
    """Retire a seva the way the application does, optionally soft-deleting."""
    row.status = SevaStatus.CLOSED
    row.end_date = date(2026, 8, 30)
    if soft_delete:
        row.deleted_at = datetime(2026, 8, 30, 0, 0)
    session.add(row)
    session.commit()


@pytest.mark.parametrize("soft_delete", [False, True])
def test_closed_seva_releases_a_sangat_centre_move(
    migrated_session: Session, soft_delete: bool
) -> None:
    """A retired seva must not pin a person to a centre for good.

    The guard matched every seva row that had ever existed, so ending one left
    the person blocked with no way out: an operational placement cannot be
    issued at their own home centre to satisfy it instead.
    """
    world = _world(migrated_session)
    row = _valid_assignment(world)
    migrated_session.add(row)
    migrated_session.commit()
    _close(migrated_session, row, soft_delete=soft_delete)

    migrated_session.execute(
        text("UPDATE sangat SET centre_id = :centre_id WHERE id = :sangat_id"),
        {"centre_id": world.centre_b.id, "sangat_id": world.sangat_a.id},
    )
    migrated_session.commit()

    moved = migrated_session.execute(
        text("SELECT centre_id FROM sangat WHERE id = :sid"), {"sid": world.sangat_a.id}
    ).first()
    assert moved is not None and moved[0] == world.centre_b.id


def test_closed_seva_releases_an_event_centre_move(migrated_session: Session) -> None:
    world = _world(migrated_session)
    row = _valid_assignment(world)
    migrated_session.add(row)
    migrated_session.commit()
    _close(migrated_session, row, soft_delete=False)

    migrated_session.execute(
        text("UPDATE event SET centre_id = :centre_id WHERE id = :event_id"),
        {"centre_id": world.centre_b.id, "event_id": world.event_a.id},
    )
    migrated_session.commit()

    moved = migrated_session.execute(
        text("SELECT centre_id FROM event WHERE id = :eid"), {"eid": world.event_a.id}
    ).first()
    assert moved is not None and moved[0] == world.centre_b.id


def test_closed_seva_releases_a_sevadar_relink(migrated_session: Session) -> None:
    world = _world(migrated_session)
    row = _valid_assignment(world)
    migrated_session.add(row)
    migrated_session.commit()
    _close(migrated_session, row, soft_delete=False)

    # sevadar.sangat_id is unique, so the relink needs a person who has none.
    unlinked = Sangat(
        centre_id=world.centre_b.id,
        first_name="Person C",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    migrated_session.add(unlinked)
    migrated_session.commit()

    migrated_session.execute(
        text("UPDATE sevadar SET sangat_id = :sangat_id WHERE id = :sevadar_id"),
        {"sangat_id": unlinked.id, "sevadar_id": world.sevadar_a.id},
    )
    migrated_session.commit()

    relinked = migrated_session.execute(
        text("SELECT sangat_id FROM sevadar WHERE id = :sid"), {"sid": world.sevadar_a.id}
    ).first()
    assert relinked is not None and relinked[0] == unlinked.id


def test_closed_seva_releases_a_seva_area_event_type_change(
    migrated_session: Session,
) -> None:
    world = _world(migrated_session)
    row = _valid_assignment(world)
    migrated_session.add(row)
    migrated_session.commit()
    _close(migrated_session, row, soft_delete=False)

    other_type = migrated_session.exec(select(EventType).where(EventType.code == "ASSIGN-B")).one()
    migrated_session.execute(
        text("UPDATE seva_area SET event_type_id = :tid WHERE id = :aid"),
        {"tid": other_type.id, "aid": world.area_a.id},
    )
    migrated_session.commit()

    changed = migrated_session.execute(
        text("SELECT event_type_id FROM seva_area WHERE id = :aid"), {"aid": world.area_a.id}
    ).first()
    assert changed is not None and changed[0] == other_type.id


def test_live_seva_still_blocks_a_sangat_centre_move(migrated_session: Session) -> None:
    """The guard must still hold for an ACTIVE assignment."""
    world = _world(migrated_session)
    migrated_session.add(_valid_assignment(world))
    migrated_session.commit()

    with pytest.raises(IntegrityError, match="centre change would invalidate"):
        migrated_session.execute(
            text("UPDATE sangat SET centre_id = :centre_id WHERE id = :sangat_id"),
            {"centre_id": world.centre_b.id, "sangat_id": world.sangat_a.id},
        )
        migrated_session.commit()
    migrated_session.rollback()


def test_sevadar_route_moves_centre_through_the_shared_service(
    migrated_session: Session,
) -> None:
    """The sevadar screen edits the same sangat centre field as the sangat screen.

    Both endpoints go through one move implementation, so the destination
    checks and the seva-scope translation cannot drift between them.
    """
    world = _world(migrated_session)
    actor = User(username="sevadar-centre-mover")
    migrated_session.add(actor)
    migrated_session.commit()
    national = migrated_session.exec(
        select(RoleModel).where(RoleModel.is_national == True)  # noqa: E712 - SQL boolean
    ).first()
    assert national is not None
    migrated_session.add(UserCentreRole(user_id=actor.id, role_id=national.id, centre_id=None))
    migrated_session.commit()

    sevadar_id = world.sevadar_a.id
    sangat_id = world.sangat_a.id
    destination_id = world.centre_b.id
    actor_id = actor.id
    migrated_session.expunge_all()
    actor = migrated_session.get(User, actor_id)
    assert actor is not None

    update_sevadar(
        db=migrated_session,
        current_user=actor,
        access=EffectiveAccess(
            national_permissions=frozenset({"sevadar.write"}),
            centre_permissions={},
            role_names=(),
            is_national=True,
        ),
        sevadar_id=sevadar_id,
        body=SevadarUpdate(centre_id=destination_id),
    )

    moved = migrated_session.execute(
        text("SELECT centre_id FROM sangat WHERE id = :sid"), {"sid": sangat_id}
    ).first()
    assert moved is not None and moved[0] == destination_id


def test_sevadar_route_rejects_a_centre_move_blocked_by_live_seva(
    migrated_session: Session,
) -> None:
    """The seva-scope abort must read the same on both endpoints."""
    world = _world(migrated_session)
    migrated_session.add(_valid_assignment(world))
    actor = User(username="sevadar-blocked-mover")
    migrated_session.add(actor)
    migrated_session.commit()

    sevadar_id = world.sevadar_a.id
    destination_id = world.centre_b.id
    actor_id = actor.id
    migrated_session.expunge_all()
    actor = migrated_session.get(User, actor_id)
    assert actor is not None

    with pytest.raises(HTTPException) as caught:
        update_sevadar(
            db=migrated_session,
            current_user=actor,
            access=EffectiveAccess(
                national_permissions=frozenset({"sevadar.write"}),
                centre_permissions={},
                role_names=(),
                is_national=True,
            ),
            sevadar_id=sevadar_id,
            body=SevadarUpdate(centre_id=destination_id),
        )
    migrated_session.rollback()

    assert caught.value.status_code == 409
    assert "seva" in str(caught.value.detail).lower()


def test_open_v1_attendance_does_not_block_status_change(migrated_session: Session) -> None:
    world = _world(migrated_session)
    world.sevadar_a.status = SevadarStatus.ACTIVE
    migrated_session.add(world.sevadar_a)
    migrated_session.add(
        SevadarAttendance(
            sevadar_id=world.sevadar_a.id,
            centre_id=world.centre_a.id,
            start_time=datetime(2026, 8, 1, 9),
            source=AttendanceSource.LEGACY,
        )
    )
    migrated_session.commit()

    assert_no_open_attendance_before_status_change(
        migrated_session,
        world.sevadar_a.id,
        SevadarStatus.CLOSED,
    )
