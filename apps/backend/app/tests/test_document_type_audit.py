"""Sevadar document type create/update produce audit evidence (Plan 10 gap closure)."""

from __future__ import annotations

import pytest
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.role_enum import Role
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
    assert create_rows[0].new_value == "Working With Children Check"

    updated = authz_client.patch(
        f"/api/v1/sevadar-document-types/{type_id}",
        json={"is_required": True},
    )
    assert updated.status_code == 200, updated.text

    update_rows = session.exec(
        select(AuditLog).where(
            AuditLog.action == "document_type.update",
            AuditLog.entity_id == type_id,
        )
    ).all()
    assert len(update_rows) == 1
    assert update_rows[0].field == "is_required"
