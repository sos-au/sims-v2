"""Sevadar list age column and min/max age filters."""

from __future__ import annotations

from datetime import date

import pytest
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole

API = "/api/v1/sevadars"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _make_centre(session: Session, code: str = "AGE") -> Centre:
    centre = Centre(name=f"Centre {code}", code=code, state="VIC")
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _make_admin(session: Session, username: str, centre_id: str) -> User:
    user = User(username=username, email=f"{username}@sims.org.au")
    session.add(user)
    session.commit()
    session.refresh(user)
    role_row = session.exec(
        select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)
    ).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()
    return user


def _make_sevadar(
    session: Session,
    centre_id: str,
    first_name: str,
    *,
    birth_year: int | None,
) -> Sevadar:
    sangat = Sangat(
        centre_id=centre_id,
        first_name=first_name,
        last_name="Test",
        gender=GenderEnum.FEMALE,
        mobile="0400111222",
    )
    session.add(sangat)
    session.flush()
    sevadar = Sevadar(
        sangat_id=sangat.id,
        status=SevadarStatus.ACTIVE,
        birth_year=birth_year,
    )
    session.add(sevadar)
    session.commit()
    session.refresh(sevadar)
    return sevadar


def test_list_includes_age_and_filters_by_min_max(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_admin(session, "age-admin", centre.id)
    authz_client.set_user(user)

    year = date.today().year
    young = _make_sevadar(session, centre.id, "Young", birth_year=year - 25)
    mid = _make_sevadar(session, centre.id, "Mid", birth_year=year - 40)
    old = _make_sevadar(session, centre.id, "Old", birth_year=year - 70)
    _make_sevadar(session, centre.id, "Unknown", birth_year=None)

    all_rows = authz_client.get(API, params={"centre_id": centre.id})
    assert all_rows.status_code == 200, all_rows.text
    by_name = {row["first_name"]: row for row in all_rows.json()["items"]}
    assert by_name["Young"]["age"] == 25
    assert by_name["Mid"]["age"] == 40
    assert by_name["Old"]["age"] == 70
    assert by_name["Unknown"]["age"] is None

    filtered = authz_client.get(
        API,
        params={"centre_id": centre.id, "min_age": 30, "max_age": 50},
    )
    assert filtered.status_code == 200, filtered.text
    names = {row["first_name"] for row in filtered.json()["items"]}
    assert names == {"Mid"}
    assert young.id not in {row["id"] for row in filtered.json()["items"]}
    assert old.id not in {row["id"] for row in filtered.json()["items"]}

    min_only = authz_client.get(API, params={"centre_id": centre.id, "min_age": 60})
    assert {row["first_name"] for row in min_only.json()["items"]} == {"Old"}

    bad = authz_client.get(
        API,
        params={"centre_id": centre.id, "min_age": 50, "max_age": 20},
    )
    assert bad.status_code == 422
