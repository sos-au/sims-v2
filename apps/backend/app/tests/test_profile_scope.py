"""Plan 07 profile scope and duplicate-review coverage."""

from __future__ import annotations

import pytest
from sqlmodel import Session, select

from app.models.centre import Centre, CentreType
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.auth import get_effective_access

API = "/api/v1"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _user(session: Session, username: str) -> User:
    user = User(username=username, email=f"{username}@example.invalid")
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _assign(session: Session, user: User, role: Role, centre_id: str | None) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def test_parent_scope_includes_active_satellite_only(session: Session) -> None:
    parent = Centre(name="Profile Parent", code="PROF-P")
    active = Centre(
        name="Profile Active Satellite",
        code="PROF-A",
        centre_type=CentreType.SATELLITE,
        parent_centre_id=parent.id,
    )
    inactive = Centre(
        name="Profile Inactive Satellite",
        code="PROF-I",
        centre_type=CentreType.SATELLITE,
        parent_centre_id=parent.id,
        is_active=False,
    )
    session.add_all([parent, active, inactive])
    session.commit()
    operator = _user(session, "profile-parent")
    _assign(session, operator, Role.COORDINATOR, parent.id)

    access = get_effective_access(session, operator.id)
    assert parent.id in access.centre_ids
    assert active.id in access.centre_ids
    assert inactive.id not in access.centre_ids


def test_duplicate_review_blocks_new_sangat_without_attachment(
    authz_client, session: Session
) -> None:
    centre = Centre(name="Duplicate Centre", code="DUP-P")
    session.add(centre)
    session.commit()
    existing = Sangat(
        centre_id=centre.id,
        first_name="Asha",
        last_name="Kaur",
        mobile="0400 111 222",
        gender=GenderEnum.FEMALE,
    )
    session.add(existing)
    session.commit()
    operator = _user(session, "duplicate-review")
    _assign(session, operator, Role.CENTRE_ADMIN, centre.id)
    authz_client.set_user(operator)

    review = authz_client.post(
        f"{API}/sangat/duplicate-candidates",
        json={
            "centre_id": centre.id,
            "first_name": "Asha",
            "last_name": "Kaur",
            "mobile": "0400111222",
            "email": "ASHA@example.invalid",
        },
    )
    assert review.status_code == 200, review.text
    assert review.json()[0]["candidate_id"] == existing.id
    assert review.json()[0]["score"] >= 0.9

    create = authz_client.post(
        f"{API}/sangat",
        json={
            "centre_id": centre.id,
            "first_name": "Asha",
            "last_name": "Kaur",
            "gender": "FEMALE",
            "mobile": "0400111222",
            "family": {"suburb": "Carlton"},
        },
    )
    assert create.status_code == 409, create.text
    assert (
        create.json()["detail"]["message"]
        == "Review likely duplicate profiles before creating a new person."
    )
    assert session.exec(select(Sangat).where(Sangat.centre_id == centre.id)).all() == [existing]
