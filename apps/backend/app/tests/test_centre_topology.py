"""Plan 07 centre topology lifecycle coverage."""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.centre import (
    Centre,
    CentreClassification,
    CentreCreate,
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


def _centre_admin(session: Session, centre_id: str) -> User:
    user = User(username="topology-centre-admin", email="topology-centre@example.invalid")
    session.add(user)
    session.flush()
    role = session.exec(select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre_id))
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


def test_centre_code_is_immutable_after_publication(authz_client, session: Session) -> None:
    centre = Centre(name="Immutable Code Centre", code="IMM-CODE")
    session.add(centre)
    session.commit()
    operator = _national_admin(session)
    authz_client.set_user(operator)

    response = authz_client.patch(f"{API}/{centre.id}", json={"code": "NEW-CODE"})

    assert response.status_code == 422
    session.refresh(centre)
    assert centre.code == "IMM-CODE"


def test_centre_create_rejects_operator_code(authz_client, session: Session) -> None:
    operator = _national_admin(session)
    authz_client.set_user(operator)

    response = authz_client.post(
        API,
        json={
            "name": "Operator Code Centre",
            "code": "DUP-CODE",
            "classification": "CONSTRUCTION_SITE",
        },
    )

    assert response.status_code == 422


def test_centre_requests_do_not_accept_operator_code_or_timezone() -> None:
    with pytest.raises(ValueError):
        CentreCreate(name="Operator Code", code="OPERATOR", state="VIC")
    with pytest.raises(ValueError):
        CentreCreate(
            name="Operator Timezone",
            code="OPERATOR",
            state="VIC",
            timezone="Australia/Sydney",
        )


def test_centre_creation_generates_code_and_derives_timezone(
    authz_client, session: Session
) -> None:
    operator = _national_admin(session)
    authz_client.set_user(operator)

    response = authz_client.post(
        API,
        json={
            "name": "Generated Canberra Centre",
            "classification": "CONSTRUCTION_SITE",
            "state": "ACT",
        },
    )

    assert response.status_code == 201, response.text
    centre = session.get(Centre, response.json()["id"])
    assert centre is not None
    assert centre.code == "GCC"
    assert centre.timezone == "Australia/Sydney"


def test_centre_creation_uses_safe_fallback_for_unicode_name(
    authz_client, session: Session
) -> None:
    operator = _national_admin(session)
    authz_client.set_user(operator)

    response = authz_client.post(
        API,
        json={"name": "東京", "classification": "CONSTRUCTION_SITE"},
    )

    assert response.status_code == 201, response.text
    centre = session.get(Centre, response.json()["id"])
    assert centre is not None
    assert centre.code.startswith("CTR")


def test_centre_create_rejects_non_parent_satellite_parent(authz_client, session: Session) -> None:
    invalid_parent = Centre(
        name="Construction Parent",
        code="CONSTRUCTION",
        classification=CentreClassification.CONSTRUCTION_SITE,
    )
    session.add(invalid_parent)
    session.commit()
    operator = _national_admin(session)
    authz_client.set_user(operator)

    response = authz_client.post(
        API,
        json={
            "name": "Invalid Satellite",
            "classification": "SATSANG",
            "hierarchy_role": "SATELLITE",
            "parent_centre_id": invalid_parent.id,
        },
    )

    assert response.status_code == 422


def test_centre_update_rejects_published_hierarchy_role_change(
    authz_client, session: Session
) -> None:
    parent = Centre(name="Role Parent", code="ROLE-P")
    satellite = Centre(
        name="Role Satellite",
        code="ROLE-S",
        hierarchy_role=CentreHierarchyRole.SATELLITE,
        parent_centre_id=parent.id,
    )
    session.add_all([parent, satellite])
    session.commit()
    operator = _national_admin(session)
    authz_client.set_user(operator)

    response = authz_client.patch(
        f"{API}/{satellite.id}",
        json={"hierarchy_role": "PARENT", "parent_centre_id": None},
    )

    assert response.status_code == 409
    session.refresh(satellite)
    assert satellite.hierarchy_role == CentreHierarchyRole.SATELLITE


def test_scoped_admin_cannot_create_parent_centre(authz_client, session: Session) -> None:
    centre = Centre(name="Scoped Parent Source", code="SCOPED-P")
    session.add(centre)
    session.commit()
    operator = _centre_admin(session, centre.id)
    authz_client.set_user(operator)

    response = authz_client.post(
        API,
        json={
            "name": "Scoped New Parent",
            "classification": "SATSANG",
            "hierarchy_role": "PARENT",
        },
    )

    assert response.status_code == 403


def test_centre_update_audits_notes(authz_client, session: Session) -> None:
    centre = Centre(name="Audited Notes Centre", code="AUDIT-NOTES")
    session.add(centre)
    session.commit()
    operator = _national_admin(session)
    authz_client.set_user(operator)

    response = authz_client.patch(f"{API}/{centre.id}", json={"notes": "Open on Sundays"})

    assert response.status_code == 200
    note_changes = session.exec(
        select(AuditLog).where(
            AuditLog.entity_type == "centre",
            AuditLog.entity_id == centre.id,
            AuditLog.field == "notes",
        )
    ).all()
    assert len(note_changes) == 1
    assert note_changes[0].old_value is None
    assert note_changes[0].new_value == "Open on Sundays"


def test_scoped_admin_cannot_create_construction_site(authz_client, session: Session) -> None:
    centre = Centre(name="Scoped Centre", code="SCOPED")
    session.add(centre)
    session.commit()
    operator = _centre_admin(session, centre.id)
    authz_client.set_user(operator)

    response = authz_client.post(
        API,
        json={
            "name": "New Construction Site",
            "classification": "CONSTRUCTION_SITE",
        },
    )

    assert response.status_code == 403


def test_national_viewer_with_scoped_admin_cannot_create_construction_site(
    authz_client, session: Session
) -> None:
    centre = Centre(name="Mixed Scope Centre", code="MIXED")
    session.add(centre)
    session.commit()
    operator = _centre_admin(session, centre.id)
    viewer_role = session.exec(
        select(RoleModel).where(RoleModel.name == Role.NATIONAL_VIEWER.value)
    ).one()
    session.add(UserCentreRole(user_id=operator.id, role_id=viewer_role.id, centre_id=None))
    session.commit()
    authz_client.set_user(operator)

    response = authz_client.post(
        API,
        json={
            "name": "Mixed Construction Site",
            "classification": "CONSTRUCTION_SITE",
        },
    )

    assert response.status_code == 403


def test_unrelated_national_role_does_not_expand_scoped_centre_list(
    authz_client, session: Session
) -> None:
    centre = Centre(name="Scoped List Centre", code="SCOPED-LIST")
    other_centre = Centre(name="Hidden List Centre", code="HIDDEN-LIST")
    session.add_all([centre, other_centre])
    session.commit()
    operator = _centre_admin(session, centre.id)
    unrelated_role = RoleModel(
        name="NATIONAL_UNRELATED",
        is_national=True,
        is_system=False,
    )
    session.add(unrelated_role)
    session.commit()
    session.add(UserCentreRole(user_id=operator.id, role_id=unrelated_role.id, centre_id=None))
    session.commit()
    authz_client.set_user(operator)

    response = authz_client.get(API)

    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == [centre.id]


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
