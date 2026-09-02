"""Regression coverage for migration 0115 open-cycle uniqueness.

One rotation cycle may occupy a centre/category/year while it is unfinished.
Once it reaches a terminal state a further cycle may run in the same year.
"""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from sqlmodel import Session, select

from app.api.routes.rotation import CycleCreateRequest, create_cycle
from app.models.centre import Centre
from app.models.rotation import OPEN_CYCLE_STATUSES, CycleStatus, RotationCycle
from app.models.seva_area import EventType, SevaArea
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.auth import EffectiveAccess

pytestmark = [pytest.mark.integration, pytest.mark.regression]

CYCLE_YEAR = 2026


def _access(centre_id: str) -> EffectiveAccess:
    return EffectiveAccess(
        national_permissions=frozenset(),
        centre_permissions={centre_id: frozenset({"rotation.read", "rotation.write"})},
        role_names=("CENTRE_ADMIN",),
        is_national=False,
    )


def _operator(session: Session) -> User:
    operator = session.get(User, "rotation-operator-1")
    if operator is None:
        operator = User(id="rotation-operator-1", username="rotation-operator-1")
        session.add(operator)
        role = session.exec(select(RoleModel).where(RoleModel.name == "NATIONAL_ADMIN")).one()
        session.add(UserCentreRole(user_id=operator.id, role_id=role.id, centre_id=None))
        session.commit()
    return operator


def _fixture(session: Session) -> tuple[Centre, SevaArea]:
    centre = Centre(name="Melbourne", code="MEL", state="VIC")
    event_type = EventType(code="ROT-UNIQ", name="Rotation uniqueness")
    category = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event_type.id,
        name="Rotation category",
        code="ROT.UNIQ.CATEGORY",
        depth=0,
    )
    session.add(centre)
    session.add(event_type)
    session.add(category)
    session.commit()
    return centre, category


def _body(centre: Centre, category: SevaArea, name: str) -> CycleCreateRequest:
    return CycleCreateRequest(
        centre_id=centre.id,
        category_area_id=category.id,
        cycle_year=CYCLE_YEAR,
        name=name,
    )


def _create(session: Session, centre: Centre, category: SevaArea, name: str) -> str:
    summary = create_cycle(
        db=session,
        current_user=_operator(session),
        access=_access(centre.id),
        body=_body(centre, category, name),
    )
    return summary.id


@pytest.mark.parametrize("blocking_status", OPEN_CYCLE_STATUSES)
def test_unfinished_cycle_blocks_another_in_same_year(
    migrated_session: Session, blocking_status: CycleStatus
) -> None:
    centre, category = _fixture(migrated_session)
    first_id = _create(migrated_session, centre, category, "First")

    first = migrated_session.get(RotationCycle, first_id)
    assert first is not None
    first.status = blocking_status
    migrated_session.add(first)
    migrated_session.commit()

    with pytest.raises(HTTPException) as excinfo:
        _create(migrated_session, centre, category, "Second")

    assert excinfo.value.status_code == 409
    assert blocking_status.value in excinfo.value.detail


@pytest.mark.parametrize("finished_status", [CycleStatus.CONFIRMED, CycleStatus.COMPLETE])
def test_finished_cycle_allows_another_in_same_year(
    migrated_session: Session, finished_status: CycleStatus
) -> None:
    centre, category = _fixture(migrated_session)
    first_id = _create(migrated_session, centre, category, "First")

    first = migrated_session.get(RotationCycle, first_id)
    assert first is not None
    first.status = finished_status
    migrated_session.add(first)
    migrated_session.commit()

    second_id = _create(migrated_session, centre, category, "Second")

    assert second_id != first_id
    cycles = migrated_session.exec(
        select(RotationCycle).where(
            RotationCycle.centre_id == centre.id,
            RotationCycle.category_area_id == category.id,
            RotationCycle.cycle_year == CYCLE_YEAR,
        )
    ).all()
    assert len(cycles) == 2


def test_only_one_open_cycle_survives_after_reopening_the_slot(
    migrated_session: Session,
) -> None:
    """A confirmed cycle frees the slot exactly once: the new cycle re-blocks it."""
    centre, category = _fixture(migrated_session)
    first_id = _create(migrated_session, centre, category, "First")

    first = migrated_session.get(RotationCycle, first_id)
    assert first is not None
    first.status = CycleStatus.CONFIRMED
    migrated_session.add(first)
    migrated_session.commit()

    _create(migrated_session, centre, category, "Second")

    with pytest.raises(HTTPException) as excinfo:
        _create(migrated_session, centre, category, "Third")

    assert excinfo.value.status_code == 409
    assert CycleStatus.DRAFT.value in excinfo.value.detail
