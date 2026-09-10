"""Real-cookie local authentication tests."""

from __future__ import annotations

import base64
from datetime import timedelta

import pytest
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.role_enum import Role
from app.models.user import AuthSession, LocalCredential, User, UserCentreRole
from app.models.user import Role as RoleModel
from app.services import local_auth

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


def test_login_uses_eight_hour_session_timeout(session):
    user = _make_user(session, "idle.timeout")
    result = local_auth.login(session, username=user.username, password=PASSWORD)

    assert result.session.idle_expires_at - result.session.last_seen_at == timedelta(hours=8)
    assert result.session.expires_at - result.session.last_seen_at == timedelta(hours=8)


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


def test_login_rejects_oversized_username_before_throttle(client):
    resp = client.post(
        f"{API}/auth/login",
        json={"username": "x" * 256, "password": PASSWORD},
    )

    assert resp.status_code == 422


def test_create_local_identity_rejects_existing_mixed_case_username(session):
    session.add(User(username="Existing.User"))
    session.commit()

    try:
        local_auth.create_local_identity(
            session, username="existing.user", password="another passphrase 123"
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
        {"username": "disabled.user", "password": "wrong passphrase 123"},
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
    audit_rows = session.exec(
        select(AuditLog).where(AuditLog.action == "auth.logout", AuditLog.entity_id == user.id)
    ).all()
    assert any(row.new_value == "revoked_all" for row in audit_rows)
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
    assert credential.iterations >= 600_000
    assert local_auth.verify_password(PASSWORD, credential)

    local_auth.ensure_local_credential(session, user, "long enough words")

    try:
        local_auth.ensure_local_credential(session, user, "short")
    except ValueError:
        pass
    else:
        raise AssertionError("weak password should fail")

    try:
        local_auth.ensure_local_credential(session, user, "password password")
    except ValueError:
        pass
    else:
        raise AssertionError("blocked password should fail")

    for bad_password in ("               ", "policy passphrase 123"):
        try:
            local_auth.ensure_local_credential(session, user, bad_password)
        except ValueError:
            pass
        else:
            raise AssertionError("context or blank password should fail")


def test_legacy_hash_verification_is_padded(monkeypatch: pytest.MonkeyPatch) -> None:
    legacy_iterations = 210_000
    salt = b"legacy-auth-salt"
    digest = local_auth._derive(PASSWORD, salt, legacy_iterations)
    credential = LocalCredential(
        user_id="legacy-user",
        password_hash=base64.b64encode(digest).decode(),
        password_salt=base64.b64encode(salt).decode(),
        iterations=legacy_iterations,
    )
    calls: list[int] = []
    original_derive = local_auth._derive

    def wrapped_derive(password: str, salt: bytes, iterations: int) -> bytes:
        _ = password, salt
        calls.append(iterations)
        return original_derive(password, salt, iterations)

    monkeypatch.setattr(local_auth, "_derive", wrapped_derive)

    assert local_auth.verify_password("wrong passphrase 123", credential) is False
    assert calls == [legacy_iterations, local_auth.PASSWORD_ITERATIONS]

    calls.clear()
    assert local_auth.verify_password(PASSWORD, credential) is True
    assert calls == [legacy_iterations]


def _set_legacy_credential(session: Session, user: User, password: str) -> LocalCredential:
    salt = b"legacy-auth-salt"
    iterations = 210_000
    credential = session.exec(
        select(LocalCredential).where(LocalCredential.user_id == user.id)
    ).one()
    credential.password_hash = base64.b64encode(
        local_auth._derive(password, salt, iterations)
    ).decode()
    credential.password_salt = base64.b64encode(salt).decode()
    credential.iterations = iterations
    session.add(credential)
    session.commit()
    session.refresh(credential)
    return credential


def test_legacy_login_rehashes_success_and_preserves_failed_credentials(session):
    user = _make_user(session, "legacy-rehash")
    credential = _set_legacy_credential(session, user, PASSWORD)

    local_auth.login(session, username=user.username, password=PASSWORD)
    session.refresh(credential)
    assert credential.iterations == local_auth.PASSWORD_ITERATIONS
    assert session.exec(
        select(AuditLog).where(
            AuditLog.action == "auth.password.rehash", AuditLog.entity_id == user.id
        )
    ).one()

    failed = _make_user(session, "legacy-rehash-failed")
    failed_credential = _set_legacy_credential(session, failed, PASSWORD)
    before = (
        failed_credential.password_hash,
        failed_credential.password_salt,
        failed_credential.iterations,
    )
    with pytest.raises(local_auth.AuthError):
        local_auth.login(session, username=failed.username, password="wrong passphrase 123")
    session.refresh(failed_credential)
    assert (
        failed_credential.password_hash,
        failed_credential.password_salt,
        failed_credential.iterations,
    ) == before
    assert (
        session.exec(
            select(AuditLog).where(
                AuditLog.action == "auth.password.rehash", AuditLog.entity_id == failed.id
            )
        ).first()
        is None
    )


def test_inactive_legacy_login_runs_current_dummy_work(session, monkeypatch: pytest.MonkeyPatch):
    user = _make_user(session, "legacy-inactive")
    credential = _set_legacy_credential(session, user, PASSWORD)
    user.is_active = False
    session.add(user)
    session.commit()
    calls: list[int] = []
    original_derive = local_auth._derive

    def wrapped_derive(password: str, salt: bytes, iterations: int) -> bytes:
        calls.append(iterations)
        return original_derive(password, salt, iterations)

    monkeypatch.setattr(local_auth, "_derive", wrapped_derive)
    with pytest.raises(local_auth.AuthError):
        local_auth.login(session, username=user.username, password=PASSWORD)
    assert calls == [credential.iterations, local_auth.PASSWORD_ITERATIONS]


def test_rehash_rolls_back_when_session_creation_fails(session, monkeypatch: pytest.MonkeyPatch):
    user = _make_user(session, "legacy-rehash-rollback")
    credential = _set_legacy_credential(session, user, PASSWORD)
    before = (credential.password_hash, credential.password_salt, credential.iterations)

    def fail_session(*args, **kwargs):
        raise RuntimeError("session creation failed")

    monkeypatch.setattr(local_auth, "create_session", fail_session)
    with pytest.raises(RuntimeError, match="session creation failed"):
        local_auth.login(session, username=user.username, password=PASSWORD)
    session.rollback()
    session.expire_all()
    refreshed = session.exec(
        select(LocalCredential).where(LocalCredential.user_id == user.id)
    ).one()
    assert (refreshed.password_hash, refreshed.password_salt, refreshed.iterations) == before
    assert (
        session.exec(
            select(AuditLog).where(
                AuditLog.action == "auth.password.rehash", AuditLog.entity_id == user.id
            )
        ).first()
        is None
    )
    assert session.exec(select(AuthSession).where(AuthSession.user_id == user.id)).all() == []


def test_forced_change_session_restricts_routes_until_password_change(client, session):
    user = _make_user(session, "forced-change")
    _assign(session, user, Role.NATIONAL_VIEWER)
    credential = session.exec(
        select(LocalCredential).where(LocalCredential.user_id == user.id)
    ).one()
    credential.force_change = True
    session.add(credential)
    session.commit()

    login = client.post(f"{API}/auth/login", json={"username": user.username, "password": PASSWORD})
    assert login.status_code == 200
    assert login.json()["password_change_required"] is True
    assert client.get(f"{API}/users/me").status_code == 403

    changed = client.post(
        f"{API}/auth/password/change",
        json={"current_password": PASSWORD, "new_password": "a completely new passphrase 456"},
        headers={"x-csrf-token": login.json()["csrf_token"]},
    )
    assert changed.status_code == 200, changed.text
    session.refresh(credential)
    assert credential.force_change is False
    assert all(
        row.revoked_at is not None
        for row in session.exec(select(AuthSession).where(AuthSession.user_id == user.id)).all()
    )


def test_legacy_password_above_new_max_still_verifies() -> None:
    legacy_iterations = 210_000
    legacy_password = "x" * (local_auth.PASSWORD_MAX_LENGTH + 1)
    salt = b"legacy-long-password"
    digest = local_auth._derive(legacy_password, salt, legacy_iterations)
    credential = LocalCredential(
        user_id="legacy-long-user",
        password_hash=base64.b64encode(digest).decode(),
        password_salt=base64.b64encode(salt).decode(),
        iterations=legacy_iterations,
    )

    assert local_auth.verify_password(legacy_password, credential) is True


def test_overlong_password_verification_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[int, int]] = []
    original_derive = local_auth._derive

    def wrapped_derive(password: str, salt: bytes, iterations: int) -> bytes:
        _ = salt
        calls.append((len(password), iterations))
        return original_derive(password, salt, iterations)

    monkeypatch.setattr(local_auth, "_derive", wrapped_derive)

    overlong = "x" * (local_auth.PASSWORD_VERIFY_MAX_LENGTH + 1)
    assert local_auth.verify_password(overlong, None) is False
    assert calls == [(0, local_auth.PASSWORD_ITERATIONS)]


def test_pending_principal_has_zero_effective_permissions(client, session):
    user = _make_user(session, "pending-auth")
    _assign(session, user, Role.VIEWER, centre_id=None)
    login = client.post(f"{API}/auth/login", json={"username": user.username, "password": PASSWORD})
    assert login.status_code == 200
    data = client.get(f"{API}/users/me").json()
    assert data["permissions"] == []
    assert data["centre_ids"] == []


def test_successful_login_records_audit_evidence(client, session):
    user = _make_user(session, "audit.login")
    _assign(session, user, Role.NATIONAL_VIEWER)

    resp = client.post(f"{API}/auth/login", json={"username": "audit.login", "password": PASSWORD})
    assert resp.status_code == 200, resp.text

    rows = session.exec(
        select(AuditLog).where(AuditLog.action == "auth.login", AuditLog.entity_id == user.id)
    ).all()
    assert len(rows) == 1
    assert rows[0].created_by == user.id


def test_failed_login_creates_no_audit_evidence(client, session):
    user = _make_user(session, "audit.denied")
    _assign(session, user, Role.NATIONAL_VIEWER)

    resp = client.post(
        f"{API}/auth/login", json={"username": "audit.denied", "password": "wrong passphrase 123"}
    )
    assert resp.status_code == 401

    unknown = client.post(
        f"{API}/auth/login", json={"username": "no.such.user", "password": PASSWORD}
    )
    assert unknown.status_code == 401

    disabled = _make_user(session, "audit.disabled")
    disabled.is_active = False
    session.add(disabled)
    session.commit()
    inactive = client.post(
        f"{API}/auth/login", json={"username": disabled.username, "password": PASSWORD}
    )
    assert inactive.status_code == 401

    rows = session.exec(select(AuditLog).where(AuditLog.action.like("auth.login%"))).all()
    assert rows == []


def test_logout_records_audit_evidence(client, session):
    user = _make_user(session, "audit.logout")
    _assign(session, user, Role.NATIONAL_VIEWER)
    login = client.post(
        f"{API}/auth/login", json={"username": "audit.logout", "password": PASSWORD}
    )
    assert login.status_code == 200

    resp = client.post(f"{API}/auth/logout", headers={"x-csrf-token": login.json()["csrf_token"]})
    assert resp.status_code == 200, resp.text

    rows = session.exec(
        select(AuditLog).where(AuditLog.action == "auth.logout", AuditLog.entity_id == user.id)
    ).all()
    assert len(rows) == 1
    assert rows[0].new_value == "revoked"


def test_self_password_change_records_audit_evidence(client, session):
    user = _make_user(session, "audit.pwchange")
    _assign(session, user, Role.NATIONAL_VIEWER)
    login = client.post(
        f"{API}/auth/login", json={"username": "audit.pwchange", "password": PASSWORD}
    )
    assert login.status_code == 200

    resp = client.post(
        f"{API}/auth/password/change",
        json={"current_password": PASSWORD, "new_password": "a brand new passphrase 456"},
        headers={"x-csrf-token": login.json()["csrf_token"]},
    )
    assert resp.status_code == 200, resp.text

    rows = session.exec(
        select(AuditLog).where(
            AuditLog.action == "user.password_self_change", AuditLog.entity_id == user.id
        )
    ).all()
    assert len(rows) == 1


def test_password_verification_rejects_iterations_above_parser_bound() -> None:
    credential = LocalCredential(
        user_id="too-many-iterations",
        password_hash=base64.b64encode(b"x" * 32).decode(),
        password_salt=base64.b64encode(b"salt").decode(),
        iterations=local_auth.PASSWORD_MAX_ITERATIONS + 1,
    )
    assert local_auth.verify_password(PASSWORD, credential) is False
