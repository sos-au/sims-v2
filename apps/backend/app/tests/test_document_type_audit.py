"""Sevadar document type create/update produce audit evidence (Plan 10 gap closure)."""

from __future__ import annotations

import pytest
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sevadar_document import SevadarDocumentType
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _make_centre(session: Session, code: str = "AUD") -> Centre:
    centre = Centre(name=f"Centre {code}", code=code, state="NSW")
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _make_user(session: Session, username: str = "doctype-admin") -> User:
    user = User(username=username, email=f"{username}@sims.org.au")
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _assign(session: Session, user: User, centre_id: str, role: Role = Role.CENTRE_ADMIN) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def test_document_type_create_and_update_persist_audit_evidence(
    authz_client, session: Session
) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    created = authz_client.post(
        "/api/v1/sevadar-document-types",
        json={"centre_id": centre.id, "name": "Working With Children Check", "code": "WWCC"},
    )
    assert created.status_code == 201, created.text
    type_id = created.json()["id"]

    create_rows = session.exec(
        select(AuditLog).where(
            AuditLog.action == "document_type.create",
            AuditLog.entity_id == type_id,
        )
    ).all()
    assert len(create_rows) == 1
    assert create_rows[0].entity_type == "sevadar_document_type"
    assert create_rows[0].field == "catalogue"
    assert "'catalogue_label': 'Working With Children Check'" in create_rows[0].new_value
    assert "'code': 'WWCC'" in create_rows[0].new_value
    assert "'is_required': False" in create_rows[0].new_value
    assert "'allows_multiple': False" in create_rows[0].new_value

    updated = authz_client.patch(
        f"/api/v1/sevadar-document-types/{type_id}",
        json={"is_required": True, "is_active": False},
    )
    assert updated.status_code == 200, updated.text

    update_rows = session.exec(
        select(AuditLog).where(
            AuditLog.action == "document_type.update",
            AuditLog.entity_id == type_id,
        )
    ).all()
    assert {row.field for row in update_rows} == {"is_required", "is_active"}

    outside = _make_centre(session, "OUT")
    denied = authz_client.post(
        "/api/v1/sevadar-document-types",
        json={"centre_id": outside.id, "name": "Outside", "code": "OUT"},
    )
    assert denied.status_code == 403

    managed_elsewhere = _make_centre(session, "READ")
    _assign(session, user, managed_elsewhere.id, Role.COORDINATOR)
    permission_denied = authz_client.post(
        "/api/v1/sevadar-document-types",
        json={
            "centre_id": managed_elsewhere.id,
            "name": "Coordinator cannot manage this",
            "code": "COORD",
        },
    )
    assert permission_denied.status_code == 403

    existing_elsewhere = SevadarDocumentType(
        centre_id=managed_elsewhere.id,
        name="Existing outside type",
        code="EXISTING",
    )
    session.add(existing_elsewhere)
    session.commit()
    permission_denied_update = authz_client.patch(
        f"/api/v1/sevadar-document-types/{existing_elsewhere.id}",
        json={"name": "Still outside"},
    )
    assert permission_denied_update.status_code == 403

    duplicate = authz_client.post(
        "/api/v1/sevadar-document-types",
        json={
            "centre_id": centre.id,
            "name": "Working With Children Check",
            "code": "WWCC",
        },
    )
    assert duplicate.status_code == 409
    assert (
        len(session.exec(select(AuditLog).where(AuditLog.action == "document_type.create")).all())
        == 1
    )
