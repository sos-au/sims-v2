"""The coordinator's exact host placement is not a general centre scope."""

import pytest
from fastapi import HTTPException
from sqlmodel import Session

from app.api.deps import allowed_centre_ids, assert_centre_permission
from app.models.centre import Centre, CentreType
from app.models.role_enum import ROLE_PERMISSIONS, Role, permission_id, role_id
from app.models.user import Role as RoleModel
from app.models.user import RolePermission, UserCentreRole
from app.services.auth import get_effective_access
from app.tests.tour_eoi_support import make_centre, make_user, user_with

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def test_tour_only_role_has_exact_workflow_permissions_and_no_generic_centre(session, authz_client):
    host = make_centre(session, "MEL", "Melbourne")
    satellite = Centre(
        name="Satellite", code="MSAT", centre_type=CentreType.SATELLITE, parent_centre_id=host.id
    )
    session.add(satellite)
    session.commit()
    user = user_with(session, "tc@example.test", (Role.TOUR_COORDINATOR, host.id))
    access = get_effective_access(session, user.id)

    exact = {"tour_eoi.read", "tour_eoi.allocate"}
    assert access.all_permissions == ROLE_PERMISSIONS[Role.TOUR_COORDINATOR] == exact
    assert access.can_plan_tours and access.can_plan_tour_for(host.id)
    assert not access.can_plan_tours_nationally
    assert not access.can_plan_tour_for(None) and not access.can_plan_tour_for(satellite.id)
    assert access.permissions_for(satellite.id) == access.permissions_for(None) == set()
    assert_centre_permission(access, "tour_eoi.read", host.id)
    assert access.centre_ids == set() and not access.can_access_centre(host.id)
    authz_client.set_user(user)
    me = authz_client.get("/api/v1/users/me").json()
    assert me["centre_ids"] == []
    assert me["permissions_by_centre"] == {host.id: sorted(exact)}
    assert authz_client.get("/api/v1/centres").status_code == 403


def test_mixed_roles_keep_planner_and_general_modules_in_their_own_centres(session):
    mel = make_centre(session, "MEL", "Melbourne")
    syd = make_centre(session, "SYD", "Sydney")
    user = user_with(
        session, "mixed@example.test", (Role.TOUR_COORDINATOR, mel.id), (Role.CENTRE_ADMIN, syd.id)
    )
    access = get_effective_access(session, user.id)
    assert access.can_plan_tour_for(mel.id) and not access.can_plan_tour_for(syd.id)
    assert allowed_centre_ids(access) == [syd.id]
    with pytest.raises(HTTPException):
        assert_centre_permission(access, "tour_eoi.sync", mel.id)
    assert_centre_permission(access, "tour_eoi.sync", syd.id)

    # Neither the coordinator role name at Melbourne nor a permission added to
    # a different role at Sydney is a Tour coordinator placement at Sydney.
    session.add(
        RolePermission(
            role_id=role_id(Role.CENTRE_ADMIN), permission_id=permission_id("tour_eoi.allocate")
        )
    )
    session.commit()
    assert not get_effective_access(session, user.id).can_plan_tour_for(syd.id)


@pytest.mark.parametrize("all_centres", [True, False])
def test_unscoped_tour_grant_never_acts_as_a_wildcard(session, all_centres):
    host = make_centre(session, "MEL", "Melbourne")
    user = user_with(session, "unscoped@example.test")
    session.add(
        UserCentreRole(
            user_id=user.id, role_id=role_id(Role.TOUR_COORDINATOR), all_centres=all_centres
        )
    )
    session.commit()
    access = get_effective_access(session, user.id)
    assert not access.can_plan_tours and not access.can_plan_tour_for(host.id)
    assert not access.all_permissions


@pytest.mark.parametrize("missing", ["tour_eoi.read", "tour_eoi.allocate"])
def test_scoped_planner_checks_both_runtime_grants(session: Session, missing):
    host = make_centre(session, "MEL", "Melbourne")
    user = user_with(session, "revoked@example.test", (Role.TOUR_COORDINATOR, host.id))
    session.delete(
        session.get(RolePermission, (role_id(Role.TOUR_COORDINATOR), permission_id(missing)))
    )
    session.commit()
    access = get_effective_access(session, user.id)
    assert not access.can_plan_tour_for(host.id) and not access.can_plan_tours


def test_national_viewer_plus_tour_role_is_not_a_national_planner(session):
    host = make_centre(session, "MEL", "Melbourne")
    user = user_with(
        session,
        "mixed-national@example.test",
        (Role.NATIONAL_VIEWER, None),
        (Role.TOUR_COORDINATOR, host.id),
    )
    access = get_effective_access(session, user.id)
    assert access.is_national and access.can_plan_tour_for(host.id)
    assert not access.can_plan_tours_nationally and not access.can_plan_tour_for("unassigned")


def _custom_role_user(session: Session, email: str, *, owner_centre_id: str | None) -> str:
    """Give a user a custom role with the national planning permissions."""
    user = make_user(session, email)
    role = RoleModel(
        name=f"CUSTOM_{user.username.upper()}",
        label="Tour Committee",
        label_key=f"tour committee {user.username}",
        is_system=False,
        is_national=owner_centre_id is None,
        owner_centre_id=owner_centre_id,
    )
    session.add(role)
    session.flush()
    for code in ("tour_eoi.read", "tour_eoi.allocate", "tour.manage"):
        session.add(RolePermission(role_id=role.id, permission_id=permission_id(code)))
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=owner_centre_id))
    session.commit()
    return user.id


def test_any_national_role_with_the_planning_permissions_plans_nationally(session):
    host = make_centre(session, "MEL", "Melbourne")
    access = get_effective_access(
        session, _custom_role_user(session, "committee@example.test", owner_centre_id=None)
    )
    assert "NATIONAL_ADMIN" not in access.role_names
    assert access.can_plan_tours_nationally and access.can_plan_tours
    assert access.can_plan_tour_for(host.id)


def test_centre_role_with_the_planning_permissions_is_not_a_national_planner(session):
    host = make_centre(session, "MEL", "Melbourne")
    access = get_effective_access(
        session,
        _custom_role_user(session, "centre-committee@example.test", owner_centre_id=host.id),
    )
    assert not access.can_plan_tours_nationally
    assert not access.can_plan_tour_for(host.id)
