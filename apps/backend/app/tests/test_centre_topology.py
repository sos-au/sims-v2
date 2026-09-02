"""Plan 07 centre topology lifecycle coverage."""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from sqlmodel import Session, select

from app.models.centre import (
    Centre,
    CentreClassification,
    CentreHierarchyRole,
)
from app.models.role_enum import Role
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.catalogue_scope import resolve_catalogue_centre, validate_centre_topology

API = "/api/v1/centres"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _national_admin(session: Session) -> User:
    user = User(username="topology-admin", email="topology@example.invalid")
    session.add(user)
    session.flush()
    role = session.exec(select(RoleModel).where(RoleModel.name == Role.NATIONAL_ADMIN.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=None))
    session.commit()
    return user


def test_centre_update_rejects_self_parent_and_parent_with_satellites(
    authz_client, session: Session
) -> None:
    parent = Centre(name="Topology Parent", code="TOP-P")
    child = Centre(
        name="Topology Child",
        code="TOP-C",
        hierarchy_role=CentreHierarchyRole.SATELLITE,
        parent_centre_id=parent.id,
    )
    session.add_all([parent, child])
    session.commit()
    operator = _national_admin(session)
    authz_client.set_user(operator)

    self_parent = authz_client.patch(f"{API}/{child.id}", json={"parent_centre_id": child.id})
    assert self_parent.status_code == 422

    deactivate_parent = authz_client.post(
        f"{API}/{parent.id}/deactivate", json={"reason": "close site"}
    )
    assert deactivate_parent.status_code == 409

    classification_change = authz_client.patch(
        f"{API}/{parent.id}",
        json={
            "classification": "CONSTRUCTION_SITE",
            "hierarchy_role": None,
            "parent_centre_id": None,
        },
    )
    assert classification_change.status_code == 409


def test_validate_topology_rejects_satellite_self_parent_and_existing_children(
    session: Session,
) -> None:
    parent = Centre(name="Direct Parent", code="DIRECT-P")
    child = Centre(
        name="Direct Child",
        code="DIRECT-C",
        hierarchy_role=CentreHierarchyRole.SATELLITE,
        parent_centre_id=parent.id,
    )
    alternate_parent = Centre(name="Alternate Parent", code="DIRECT-A")
    session.add_all([parent, child, alternate_parent])
    session.commit()

    with pytest.raises(HTTPException) as self_parent:
        validate_centre_topology(
            session,
            CentreClassification.SATSANG,
            CentreHierarchyRole.SATELLITE,
            parent.id,
            centre_id=parent.id,
        )
    assert self_parent.value.status_code == 422

    with pytest.raises(HTTPException) as existing_children:
        validate_centre_topology(
            session,
            CentreClassification.SATSANG,
            CentreHierarchyRole.SATELLITE,
            alternate_parent.id,
            centre_id=parent.id,
        )
    assert existing_children.value.status_code == 409


def test_satellite_deactivation_increments_topology_version(authz_client, session: Session) -> None:
    parent = Centre(name="Topology Parent 2", code="TOP-2")
    child = Centre(
        name="Topology Child 2",
        code="TOP-3",
        hierarchy_role=CentreHierarchyRole.SATELLITE,
        parent_centre_id=parent.id,
    )
    session.add_all([parent, child])
    session.commit()
    operator = _national_admin(session)
    authz_client.set_user(operator)

    response = authz_client.post(f"{API}/{child.id}/deactivate", json={"reason": "closed"})
    assert response.status_code == 200, response.text
    assert response.json()["is_active"] is False
    assert response.json()["topology_version"] == 2


def test_construction_site_has_no_hierarchy_or_parent(authz_client, session: Session) -> None:
    operator = _national_admin(session)
    authz_client.set_user(operator)
    response = authz_client.post(
        API,
        json={
            "name": "Construction Site",
            "code": "CONST",
            "classification": "CONSTRUCTION_SITE",
            "hierarchy_role": "PARENT",
        },
    )
    assert response.status_code == 422


def test_satellite_uses_parent_catalogue_without_duplicate_scope(session: Session) -> None:
    parent = Centre(
        name="Catalogue Parent",
        code="CAT-P",
        classification=CentreClassification.SATSANG,
        hierarchy_role=CentreHierarchyRole.PARENT,
    )
    satellite = Centre(
        name="Catalogue Satellite",
        code="CAT-S",
        classification=CentreClassification.SATSANG,
        hierarchy_role=CentreHierarchyRole.SATELLITE,
        parent_centre_id=parent.id,
    )
    session.add_all([parent, satellite])
    session.commit()
    assert resolve_catalogue_centre(session, satellite.id) == parent.id
