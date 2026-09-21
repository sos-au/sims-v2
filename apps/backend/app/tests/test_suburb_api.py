"""Suburb catalogue CRUD, authorization, and audit behaviour."""

from __future__ import annotations

import pytest
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.centre import AustralianState, Centre
from app.models.family import Family
from app.models.role_enum import Role
from app.models.suburb import Suburb
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]
API = "/api/v1"


def _make_centre(session: Session, code: str = "MEL") -> Centre:
    centre = Centre(name=f"Centre {code}", code=code, state=AustralianState.VIC)
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _make_user(session: Session, username: str = "suburb-admin") -> User:
    user = User(username=username, email=f"{username}@sims.org.au")
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _assign(session: Session, user: User, centre_id: str, role: Role = Role.CENTRE_ADMIN) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def test_suburb_crud_is_permission_gated_and_audited(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    created = authz_client.post(
        f"{API}/suburbs",
        json={"name": " Geelong ", "state": "VIC", "postcode": "3220"},
    )
    assert created.status_code == 201, created.text
    suburb_id = created.json()["id"]
    assert created.json()["name"] == "Geelong"
    assert created.json()["postcode"] == "3220"

    managed = authz_client.get(f"{API}/suburbs/manage", params={"state": "VIC"})
    assert managed.status_code == 200, managed.text
    managed_row = next(item for item in managed.json() if item["id"] == suburb_id)
    assert managed_row == {
        "id": suburb_id,
        "name": "Geelong",
        "postcode": "3220",
        "state": "VIC",
    }

    duplicate = authz_client.post(
        f"{API}/suburbs",
        json={"name": "Geelong", "state": "VIC", "postcode": "3220"},
    )
    assert duplicate.status_code == 409, duplicate.text

    updated = authz_client.patch(
        f"{API}/suburbs/{suburb_id}",
        json={"name": " Carlton North ", "postcode": "3054"},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["name"] == "Carlton North"
    assert updated.json()["postcode"] == "3054"

    audit_rows = session.exec(
        select(AuditLog).where(AuditLog.entity_id == suburb_id).order_by(AuditLog.created_at)
    ).all()
    assert [row.action for row in audit_rows] == ["suburb.create", "suburb.update"]

    deleted = authz_client.delete(f"{API}/suburbs/{suburb_id}")
    assert deleted.status_code == 204, deleted.text
    assert session.get(Suburb, suburb_id) is None
    assert (
        session.exec(select(AuditLog).where(AuditLog.action == "suburb.delete")).one().entity_id
        == suburb_id
    )


def test_suburb_delete_rejects_catalogue_rows_used_by_families(
    authz_client, session: Session
) -> None:
    centre = _make_centre(session, "USE")
    user = _make_user(session, "suburb-delete")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    suburb = Suburb(name="Footscray", state=AustralianState.VIC, postcode="3011")
    family = Family(centre_id=centre.id, suburb="footscray", state=AustralianState.VIC)
    session.add_all([suburb, family])
    session.commit()
    session.refresh(suburb)

    response = authz_client.delete(f"{API}/suburbs/{suburb.id}")
    assert response.status_code == 409, response.text
    assert session.get(Suburb, suburb.id) is not None


def test_suburb_manage_requires_permission(authz_client, session: Session) -> None:
    centre = _make_centre(session, "DEN")
    user = _make_user(session, "suburb-viewer")
    _assign(session, user, centre.id, Role.VIEWER)
    authz_client.set_user(user)

    assert authz_client.get(f"{API}/suburbs/manage").status_code == 403
    assert (
        authz_client.post(
            f"{API}/suburbs",
            json={"name": "Carlton", "state": "VIC"},
        ).status_code
        == 403
    )
