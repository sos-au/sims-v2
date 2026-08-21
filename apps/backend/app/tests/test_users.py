"""User provisioning, /me and role assignment endpoints."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlmodel import Session, select

from app.core.time import utc_now
from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.local_auth import ensure_local_credential

API = "/api/v1"
PASSWORD = "valid passphrase 123"
pytestmark = pytest.mark.integration


@pytest.fixture
def session(migrated_session):
    return migrated_session


@pytest.fixture
def client(migrated_client):
    return migrated_client


def _make_user(
    session: Session,
    username: str,
    password: str = PASSWORD,
    email: str | None = None,
) -> User:
    user = User(username=username.strip().casefold(), email=email)
    session.add(user)
    session.flush()
    ensure_local_credential(session, user, password)
    session.commit()
    session.refresh(user)
    return user


def _assign(session: Session, user: User, role: Role, *, centre_id: str | None = None) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).first()
    assert role_row is not None
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def _make_centre(session: Session, code: str) -> Centre:
    centre = Centre(name=f"Centre {code}", code=code)
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _login(client, session, username: str, password: str = PASSWORD) -> str:
    """Log in and elevate session assurance for privileged integration paths."""
    resp = client.post(f"{API}/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    from app.models.user import AuthSession
    from app.services.local_auth import SESSION_COOKIE_NAME, token_digest
    from app.services.mfa_totp import ASSURANCE_TOTP

    raw = client.cookies.get(SESSION_COOKIE_NAME)
    assert raw
    row = session.exec(
        select(AuthSession).where(AuthSession.token_digest == token_digest(raw))
    ).one()
    row.assurance_level = ASSURANCE_TOTP
    from app.core.time import utc_now

    row.assurance_expires_at = utc_now() + timedelta(hours=1)
    session.add(row)
    session.commit()
    return resp.json()["csrf_token"]


def test_me_returns_roles_permissions_and_centres(client, session):
    centre = _make_centre(session, "ME")
    user = _make_user(session, "me.user", email="me@sims.org.au")
    _assign(session, user, Role.COORDINATOR, centre_id=centre.id)
    _login(client, session, user.username)

    resp = client.get(f"{API}/users/me")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["username"] == "me.user"
    assert data["email"] == "me@sims.org.au"
    assert data["roles"] == ["COORDINATOR"]
    assert data["centre_ids"] == [centre.id]
    assert data["is_national"] is False
    assert "sevadar.write" in data["permissions"]


def test_me_for_unscoped_user_is_pending(client, session):
    user = _make_user(session, "pending.user")
    _assign(session, user, Role.VIEWER, centre_id=None)
    _login(client, session, user.username)

    data = client.get(f"{API}/users/me").json()
    assert data["permissions"] == [] and data["centre_ids"] == []


def test_create_user_as_national_admin_assigns_unscoped_default_role(client, session):
    admin = _make_user(session, "admin.user")
    _assign(session, admin, Role.NATIONAL_ADMIN, centre_id=None)
    csrf = _login(client, session, admin.username)

    resp = client.post(
        f"{API}/users",
        json={
            "username": "New.User",
            "password": "fresh account passphrase 123",
            "email": "new.user@sims.org.au",
            "first_name": "New",
            "last_name": "User",
        },
        headers={"x-csrf-token": csrf},
    )
    assert resp.status_code == 201, resp.text
    user = session.exec(select(User).where(User.username == "new.user")).first()
    assert user is not None
    ucr = session.exec(select(UserCentreRole).where(UserCentreRole.user_id == user.id)).first()
    assert ucr is not None and ucr.centre_id is None
    actions = session.exec(select(AuditLog.action).where(AuditLog.entity_id == user.id)).all()
    assert set(actions) >= {"user.create", "user.role_grant"}


def test_create_user_bootstrap_username_gets_admin_without_default_role(
    client, session, monkeypatch
):
    from app.services import auth as auth_service

    monkeypatch.setattr(auth_service.settings, "BOOTSTRAP_ADMIN_USERNAMES", "bootstrap")
    admin = _make_user(session, "bootstrap-admin")
    _assign(session, admin, Role.NATIONAL_ADMIN, centre_id=None)
    csrf = _login(client, session, admin.username)

    resp = client.post(
        f"{API}/users",
        json={"username": "Bootstrap", "password": "founder passphrase 123"},
        headers={"x-csrf-token": csrf},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["default_role"] is None

    user = session.exec(select(User).where(User.username == "bootstrap")).one()
    rows = session.exec(
        select(UserCentreRole, RoleModel)
        .join(RoleModel, RoleModel.id == UserCentreRole.role_id)
        .where(UserCentreRole.user_id == user.id)
    ).all()
    assert [(role.name, assignment.centre_id) for assignment, role in rows] == [
        ("NATIONAL_ADMIN", None)
    ]
    bootstrap_grant = session.exec(
        select(AuditLog).where(AuditLog.entity_id == user.id, AuditLog.action == "user.role_grant")
    ).one()
    assert bootstrap_grant.reason == "bootstrap"


def test_centre_admin_cannot_trigger_bootstrap_admin(client, session, monkeypatch):
    from app.services import auth as auth_service

    monkeypatch.setattr(auth_service.settings, "BOOTSTRAP_ADMIN_USERNAMES", "centre-bootstrap")
    centre = _make_centre(session, "CB")
    admin = _make_user(session, "centre-admin")
    _assign(session, admin, Role.CENTRE_ADMIN, centre_id=centre.id)
    csrf = _login(client, session, admin.username)

    response = client.post(
        f"{API}/users",
        json={"username": "centre-bootstrap", "password": "new passphrase 123"},
        headers={"x-csrf-token": csrf},
    )

    assert response.status_code == 201, response.text
    target = session.exec(select(User).where(User.username == "centre-bootstrap")).one()
    rows = session.exec(
        select(UserCentreRole, RoleModel)
        .join(RoleModel, RoleModel.id == UserCentreRole.role_id)
        .where(UserCentreRole.user_id == target.id)
    ).all()
    assert [(role.name, assignment.centre_id) for assignment, role in rows] == [("VIEWER", None)]


def test_assign_and_revoke_role_as_national_admin(client, session):
    centre = _make_centre(session, "RA")
    admin = _make_user(session, "admin2")
    _assign(session, admin, Role.NATIONAL_ADMIN, centre_id=None)
    target = _make_user(session, "target")
    csrf = _login(client, session, admin.username)

    resp = client.post(
        f"{API}/users/{target.id}/roles",
        json={"role_name": "CENTRE_ADMIN", "centre_id": centre.id},
        headers={"x-csrf-token": csrf},
    )
    assert resp.status_code == 201, resp.text
    assignment_id = resp.json()["id"]
    assert resp.json()["role_name"] == "CENTRE_ADMIN"
    assert resp.json()["centre_id"] == centre.id

    roles = client.get(f"{API}/users/{target.id}/roles").json()
    assert len(roles) == 1

    resp = client.delete(
        f"{API}/users/{target.id}/roles/{assignment_id}", headers={"x-csrf-token": csrf}
    )
    assert resp.status_code == 200
    assert client.get(f"{API}/users/{target.id}/roles").json() == []


def test_non_overlapping_role_regrant_is_allowed(client, session):
    centre = _make_centre(session, "TEMP")
    admin = _make_user(session, "temporal.admin")
    _assign(session, admin, Role.NATIONAL_ADMIN)
    target = _make_user(session, "temporal.target")
    csrf = _login(client, session, admin.username)
    first_expiry = utc_now() + timedelta(days=2)
    second_start = first_expiry + timedelta(minutes=1)

    first = client.post(
        f"{API}/users/{target.id}/roles",
        json={
            "role_name": "VIEWER",
            "centre_id": centre.id,
            "expires_at": first_expiry.isoformat(),
        },
        headers={"x-csrf-token": csrf},
    )
    assert first.status_code == 201, first.text

    second = client.post(
        f"{API}/users/{target.id}/roles",
        json={
            "role_name": "VIEWER",
            "centre_id": centre.id,
            "valid_from": second_start.isoformat(),
            "expires_at": (second_start + timedelta(days=2)).isoformat(),
        },
        headers={"x-csrf-token": csrf},
    )
    assert second.status_code == 201, second.text


def test_role_assignment_source_is_server_controlled(client, session):
    centre = _make_centre(session, "SOURCE")
    admin = _make_user(session, "source.admin")
    _assign(session, admin, Role.NATIONAL_ADMIN)
    target = _make_user(session, "source.target")
    csrf = _login(client, session, admin.username)

    response = client.post(
        f"{API}/users/{target.id}/roles",
        json={
            "role_name": "VIEWER",
            "centre_id": centre.id,
            "grant_source": "SYSTEM",
        },
        headers={"x-csrf-token": csrf},
    )
    assert response.status_code == 422


def test_coordinator_cannot_assign_roles(client, session):
    centre = _make_centre(session, "NC")
    coordinator = _make_user(session, "coord")
    _assign(session, coordinator, Role.COORDINATOR, centre_id=centre.id)
    target = _make_user(session, "t2")
    csrf = _login(client, session, coordinator.username)

    resp = client.post(
        f"{API}/users/{target.id}/roles",
        json={"role_name": "VIEWER", "centre_id": centre.id},
        headers={"x-csrf-token": csrf},
    )
    assert resp.status_code == 403


def test_grant_national_admin_is_idempotent(session):
    from app.services.auth import grant_national_admin

    user = _make_user(session, "idem")
    assert grant_national_admin(session, user, actor_id=user.id) is True
    assert grant_national_admin(session, user) is False
    ucrs = session.exec(select(UserCentreRole).where(UserCentreRole.user_id == user.id)).all()
    assert len(ucrs) == 1


def test_centre_admin_cannot_assign_national_or_other_centre(client, session):
    centre_x = _make_centre(session, "AX")
    centre_y = _make_centre(session, "AY")
    cadmin = _make_user(session, "cadmin")
    _assign(session, cadmin, Role.CENTRE_ADMIN, centre_id=centre_x.id)
    target = _make_user(session, "t3")
    csrf = _login(client, session, cadmin.username)

    resp = client.post(
        f"{API}/users/{target.id}/roles",
        json={"role_name": "NATIONAL_ADMIN"},
        headers={"x-csrf-token": csrf},
    )
    assert resp.status_code == 403

    resp = client.post(
        f"{API}/users/{target.id}/roles",
        json={"role_name": "VIEWER", "centre_id": centre_y.id},
        headers={"x-csrf-token": csrf},
    )
    assert resp.status_code == 403

    resp = client.post(
        f"{API}/users/{target.id}/roles",
        json={"role_name": "VIEWER", "centre_id": centre_x.id},
        headers={"x-csrf-token": csrf},
    )
    assert resp.status_code == 201, resp.text


def test_mixed_scope_user_cannot_assign_national_role(client, session):
    centre = _make_centre(session, "MIX")
    assigner = _make_user(session, "mixed.assigner")
    _assign(session, assigner, Role.NATIONAL_VIEWER)
    _assign(session, assigner, Role.CENTRE_ADMIN, centre_id=centre.id)
    target = _make_user(session, "mixed.target")
    csrf = _login(client, session, assigner.username)

    response = client.post(
        f"{API}/users/{target.id}/roles",
        json={"role_name": "NATIONAL_VIEWER"},
        headers={"x-csrf-token": csrf},
    )
    assert response.status_code == 403
