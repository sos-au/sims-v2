"""Tests for the effective-permission resolver in app.services.auth."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlmodel import Session, select

from app.core.time import utc_now_naive
from app.models.centre import Centre, CentreType
from app.models.role_enum import ALL_PERMISSIONS, ROLE_PERMISSIONS, Role
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.auth import (
    get_effective_access,
    get_user_roles_and_permissions,
)

CENTRE_X = "centre-x"
CENTRE_Y = "centre-y"
pytestmark = pytest.mark.unit


def _make_user(session: Session, email: str = "u@sims.org.au") -> User:
    user = User(username=email.split("@", 1)[0], email=email)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _assign(
    session: Session,
    user: User,
    role: Role,
    *,
    centre_id: str | None = None,
    expires_at: datetime | None = None,
) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).first()
    assert role_row is not None, f"role {role.value} not seeded"
    session.add(
        UserCentreRole(
            user_id=user.id,
            role_id=role_row.id,
            centre_id=centre_id,
            expires_at=expires_at,
        )
    )
    session.commit()


def test_expired_role_is_excluded(session: Session):
    user = _make_user(session)
    _assign(
        session,
        user,
        Role.CENTRE_ADMIN,
        centre_id=CENTRE_X,
        expires_at=utc_now_naive() - timedelta(days=1),
    )
    assert get_user_roles_and_permissions(session, user.id, CENTRE_X) == set()
    assert get_effective_access(session, user.id).centre_ids == frozenset()


def test_centre_scoped_role_does_not_grant_national_access(session: Session):
    user = _make_user(session)
    _assign(session, user, Role.CENTRE_ADMIN, centre_id=CENTRE_X)

    # Granted inside its own centre...
    assert get_user_roles_and_permissions(session, user.id, CENTRE_X) == set(
        ROLE_PERMISSIONS[Role.CENTRE_ADMIN]
    )
    # ...but nothing at the national level or in another centre.
    assert get_user_roles_and_permissions(session, user.id, None) == set()
    assert get_user_roles_and_permissions(session, user.id, CENTRE_Y) == set()

    access = get_effective_access(session, user.id)
    assert access.is_national is False
    assert access.can_access_centre(CENTRE_X) is True
    assert access.can_access_centre(CENTRE_Y) is False


def test_direct_role_at_inactive_centre_is_excluded(session: Session):
    inactive = Centre(name="Inactive Centre", code="AUTH-INACT", is_active=False)
    session.add(inactive)
    session.commit()
    user = _make_user(session, "inactive-centre@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre_id=inactive.id)

    access = get_effective_access(session, user.id)

    assert inactive.id not in access.centre_ids
    assert access.can_access_centre(inactive.id) is False
    assert get_user_roles_and_permissions(session, user.id, inactive.id) == set()


def test_national_role_grants_everything_everywhere(session: Session):
    user = _make_user(session)
    _assign(session, user, Role.NATIONAL_ADMIN, centre_id=None)

    assert get_user_roles_and_permissions(session, user.id, None) == set(ALL_PERMISSIONS)
    assert get_user_roles_and_permissions(session, user.id, CENTRE_X) == set(ALL_PERMISSIONS)

    access = get_effective_access(session, user.id)
    assert access.is_national is True
    assert access.can_access_centre(CENTRE_X) is True
    assert access.can_access_centre("any-other-centre") is True


def test_missing_user_returns_empty_set(session: Session):
    assert get_user_roles_and_permissions(session, "does-not-exist", CENTRE_X) == set()
    assert get_user_roles_and_permissions(session, None, CENTRE_X) == set()
    assert get_effective_access(session, "does-not-exist").all_permissions == frozenset()


def test_default_viewer_with_null_centre_grants_nothing(session: Session):
    """The Phase C signup default: VIEWER @ NULL centre sees nothing until scoped."""
    user = _make_user(session)
    _assign(session, user, Role.VIEWER, centre_id=None)

    assert get_user_roles_and_permissions(session, user.id, None) == set()
    assert get_user_roles_and_permissions(session, user.id, CENTRE_X) == set()
    assert get_effective_access(session, user.id).all_permissions == frozenset()


def test_national_viewer_is_read_only_everywhere(session: Session):
    user = _make_user(session)
    _assign(session, user, Role.NATIONAL_VIEWER, centre_id=None)

    perms = get_user_roles_and_permissions(session, user.id, CENTRE_X)
    assert perms == set(ROLE_PERMISSIONS[Role.NATIONAL_VIEWER])
    assert all(p.endswith(".read") for p in perms)
    assert "sangat.write" not in perms


def test_multiple_centre_assignments_are_isolated(session: Session):
    user = _make_user(session)
    _assign(session, user, Role.COORDINATOR, centre_id=CENTRE_X)
    _assign(session, user, Role.VIEWER, centre_id=CENTRE_Y)

    x_perms = get_user_roles_and_permissions(session, user.id, CENTRE_X)
    y_perms = get_user_roles_and_permissions(session, user.id, CENTRE_Y)

    assert "sevadar.write" in x_perms  # coordinator can write at X
    assert "sevadar.write" not in y_perms  # only viewer at Y
    assert y_perms == set(ROLE_PERMISSIONS[Role.VIEWER])

    access = get_effective_access(session, user.id)
    assert access.centre_ids == frozenset({CENTRE_X, CENTRE_Y})


def test_parent_placement_inherits_active_satellite_scope(session: Session):
    parent = Centre(id=CENTRE_X, name="Parent", code="PAR")
    satellite = Centre(
        id=CENTRE_Y,
        name="Satellite",
        code="SAT",
        centre_type=CentreType.SATELLITE,
        parent_centre_id=CENTRE_X,
    )
    session.add_all([parent, satellite])
    session.commit()
    user = _make_user(session, "parent@sims.org.au")
    _assign(session, user, Role.COORDINATOR, centre_id=CENTRE_X)

    assert "sevadar.write" in get_user_roles_and_permissions(session, user.id, CENTRE_Y)
    assert get_effective_access(session, user.id).centre_ids == frozenset({CENTRE_X, CENTRE_Y})


def test_revoked_and_future_placements_have_no_access(session: Session):
    user = _make_user(session, "future@sims.org.au")
    role_row = session.exec(select(RoleModel).where(RoleModel.name == Role.VIEWER.value)).one()
    now = utc_now_naive()
    session.add_all(
        [
            UserCentreRole(
                user_id=user.id,
                role_id=role_row.id,
                centre_id=CENTRE_X,
                valid_from=now + timedelta(days=1),
            ),
            UserCentreRole(
                user_id=user.id,
                role_id=role_row.id,
                centre_id=CENTRE_Y,
                revoked_at=now,
            ),
        ]
    )
    session.commit()

    assert get_effective_access(session, user.id).centre_ids == frozenset()
