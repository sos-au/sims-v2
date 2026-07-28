"""Real-cookie local authentication tests."""

from __future__ import annotations

import pytest
from sqlmodel import Session, select

from app.models.role_enum import Role
from app.models.user import AuthSession, User, UserCentreRole
from app.models.user import Role as RoleModel
from app.services import local_auth

API = "/api/v1"
PASSWORD = "ValidPass123!"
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
    local_auth.ensure_local_credential(session, user, password)
    session.commit()
    session.refresh(user)
    return user


def _assign(session: Session, user: User, role: Role, *, centre_id: str | None = None) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def test_login_sets_cookie_and_protects_me(client, session):
    user = _make_user(session, "Login.User", email="login@sims.org.au")
    _assign(session, user, Role.NATIONAL_VIEWER)

    resp = client.post(f"{API}/auth/login", json={"username": "login.user", "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    assert resp.json()["csrf_token"]
    assert local_auth.SESSION_COOKIE_NAME in client.cookies

    me = client.get(f"{API}/users/me")
    assert me.status_code == 200
    assert me.json()["username"] == "login.user"
    assert me.json()["email"] == "login@sims.org.au"


def test_login_matches_mixed_case_username(client, session):
    user = User(username="Legacy.Mixed", email="legacy.mixed@sims.org.au")
    session.add(user)
    session.flush()
    local_auth.ensure_local_credential(session, user, PASSWORD)
    session.commit()
    session.refresh(user)
    _assign(session, user, Role.NATIONAL_VIEWER)

    resp = client.post(f"{API}/auth/login", json={"username": "legacy.mixed", "password": PASSWORD})
    assert resp.status_code == 200, resp.text


def test_create_local_identity_rejects_existing_mixed_case_username(session):
    session.add(User(username="Existing.User"))
    session.commit()

    try:
        local_auth.create_local_identity(
            session, username="existing.user", password="AnotherPass123!"
        )
    except ValueError as exc:
        assert str(exc) == "username already exists"
    else:
        raise AssertionError("mixed-case username duplicate should fail")


def test_protected_route_requires_real_cookie(client):
    resp = client.get(f"{API}/users/me")
    assert resp.status_code == 401


def test_csrf_route_requires_real_cookie(client):
    resp = client.get(f"{API}/auth/csrf")
    assert resp.status_code == 401


def test_login_response_is_generic_for_unknown_disabled_and_bad_password(client, session):
    disabled = _make_user(session, "disabled.user")
    disabled.is_active = False
    session.add(disabled)
    session.commit()

    bodies = [
        {"username": "missing.user", "password": PASSWORD},
        {"username": "disabled.user", "password": PASSWORD},
        {"username": "disabled.user", "password": "WrongPass123!"},
    ]
    for body in bodies:
        resp = client.post(f"{API}/auth/login", json=body)
        assert resp.status_code == 401
        assert resp.json()["detail"] == "Invalid username or password."


def test_missing_user_login_runs_dummy_verifier(session, monkeypatch):
    calls = 0
    original_derive = local_auth._derive

    def wrapped_derive(password: str, salt: bytes, iterations: int) -> bytes:
        nonlocal calls
        calls += 1
        return original_derive(password, salt, iterations)

    monkeypatch.setattr(local_auth, "_derive", wrapped_derive)
    try:
        local_auth.login(session, username="timing-missing", password=PASSWORD)
    except local_auth.AuthError:
        pass
    else:
        raise AssertionError("missing user should not authenticate")
    assert calls == 1


def test_csrf_required_for_cookie_mutation(client, session):
    user = _make_user(session, "csrf.user")
    _assign(session, user, Role.NATIONAL_VIEWER)
    login = client.post(f"{API}/auth/login", json={"username": user.username, "password": PASSWORD})
    csrf = login.json()["csrf_token"]

    assert client.post(f"{API}/auth/logout").status_code == 401
    assert client.post(f"{API}/auth/logout", headers={"x-csrf-token": csrf}).status_code == 200
    assert client.get(f"{API}/users/me").status_code == 401


def test_logout_all_revokes_other_sessions(client, session):
    user = _make_user(session, "all.sessions")
    _assign(session, user, Role.NATIONAL_VIEWER)
    first = local_auth.login(session, username=user.username, password=PASSWORD)
    second = client.post(
        f"{API}/auth/login", json={"username": user.username, "password": PASSWORD}
    )
    assert second.status_code == 200

    resp = client.post(
        f"{API}/auth/logout-all", headers={"x-csrf-token": second.json()["csrf_token"]}
    )
    assert resp.status_code == 200
    sessions = session.exec(select(AuthSession).where(AuthSession.user_id == user.id)).all()
    assert all(session_row.revoked_at is not None for session_row in sessions)
    try:
        local_auth.authenticate_session(session, first.session_token)
    except local_auth.AuthError:
        pass
    else:
        raise AssertionError("first session should be revoked")


def test_password_policy_and_hash_configuration(session):
    user = User(username="policy")
    session.add(user)
    session.flush()
    local_auth.ensure_local_credential(session, user, PASSWORD)
    credential = session.exec(
        select(local_auth.LocalCredential).where(local_auth.LocalCredential.user_id == user.id)
    ).one()
    assert credential.iterations >= 200_000
    assert local_auth.verify_password(PASSWORD, credential)

    try:
        local_auth.ensure_local_credential(session, user, "short")
    except ValueError:
        pass
    else:
        raise AssertionError("weak password should fail")


def test_pending_principal_has_zero_effective_permissions(client, session):
    user = _make_user(session, "pending-auth")
    _assign(session, user, Role.VIEWER, centre_id=None)
    login = client.post(f"{API}/auth/login", json={"username": user.username, "password": PASSWORD})
    assert login.status_code == 200
    data = client.get(f"{API}/users/me").json()
    assert data["permissions"] == []
    assert data["centre_ids"] == []
