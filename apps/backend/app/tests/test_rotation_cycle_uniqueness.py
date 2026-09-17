"""Rotation cycle lifecycle uniqueness and database enforcement."""

from __future__ import annotations

import pytest
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.rotation import CycleStatus, RotationCycle
from app.models.seva_area import EventType, SevaArea
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole

API = "/api/v1/rotation/cycles"


def _make_user(session: Session, centre_id: str, suffix: str) -> User:
    user = User(username=f"rotation-{suffix}", email=f"rotation-{suffix}@sims.org.au")
    session.add(user)
    session.flush()
    role = session.exec(select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre_id))
    session.commit()
    session.refresh(user)
    return user


def _make_category(session: Session, centre_id: str, suffix: str) -> SevaArea:
    event_type = EventType(code=f"ROT-{suffix}", name=f"Rotation {suffix}")
    category = SevaArea(
        parent_centre_id=centre_id,
        event_type_id=event_type.id,
        name=f"Rotation category {suffix}",
        code=f"ROT.CATEGORY.{suffix}",
        depth=0,
    )
    session.add_all([event_type, category])
    session.commit()
    session.refresh(category)
    return category


def _fixture(session: Session, suffix: str) -> tuple[Centre, SevaArea, User]:
    centre = Centre(name=f"Rotation Centre {suffix}", code=f"RC{suffix}")
    session.add(centre)
    session.commit()
    session.refresh(centre)
    category = _make_category(session, centre.id, suffix)
    return centre, category, _make_user(session, centre.id, suffix.lower())


def _create(client, centre: Centre, category: SevaArea, year: int = 2026):
    return client.post(
        API,
        json={
            "centre_id": centre.id,
            "category_area_id": category.id,
            "cycle_year": year,
            "name": f"Cycle {year}",
        },
    )


pytestmark = pytest.mark.unit


def test_open_cycle_blocks_new_cycle_until_finished(authz_client, session: Session) -> None:
    centre, category, user = _fixture(session, "ROUTE")
    authz_client.set_user(user)

    first = _create(authz_client, centre, category)
    assert first.status_code == 201, first.text

    blocked = _create(authz_client, centre, category)
    assert blocked.status_code == 409, blocked.text
    assert "still DRAFT" in blocked.json()["detail"]
    assert "Confirm it" in blocked.json()["detail"]

    cycle = session.get(RotationCycle, first.json()["id"])
    assert cycle is not None
    cycle.status = CycleStatus.COMPLETE
    session.add(cycle)
    session.commit()

    replacement = _create(authz_client, centre, category)
    assert replacement.status_code == 201, replacement.text
    assert replacement.json()["id"] != first.json()["id"]


def test_cycle_year_and_name_are_validated_at_the_api_boundary(
    authz_client, session: Session
) -> None:
    centre, category, user = _fixture(session, "VALIDATION")
    authz_client.set_user(user)

    response = authz_client.post(
        API,
        json={
            "centre_id": centre.id,
            "category_area_id": category.id,
            "cycle_year": 1999,
            "name": "x" * 101,
        },
    )
    assert response.status_code == 422, response.text
