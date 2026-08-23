"""Plan 16 Package 3 — admin-mediated recovery; no self-service stubs."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlmodel import Session, select

from app.core.time import utc_now
from app.models.audit_log import AuditLog
from app.models.role_enum import Role
from app.models.user import AuthSession, User, UserCentreRole
from app.models.user import Role as RoleModel
from app.services import privileged_assurance
from app.services.local_auth import (
    SESSION_COOKIE_NAME,
    ensure_local_credential,
    token_digest,
)
from app.services.mfa_totp import ASSURANCE_PASSWORD, ASSURANCE_TOTP

API = "/api/v1"
PASSWORD = "valid passphrase 123"
NEW_PASSWORD = "replacement passphrase 456"
pytestmark = pytest.mark.integration


@pytest.fixture
def session(migrated_session):
    return migrated_session


@pytest.fixture
def client(migrated_client):
    return migrated_client


def _make_user(session: Session, username: str, password: str = PASSWORD) -> User:
    user = User(username=username.strip().casefold())
    session.add(user)
    session.flush()
    ensure_local_credential(session, user, password)
    session.commit()
    session.refresh(user)
    return user


def _assign(session: Session, user: User, role: Role) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=None))
    session.commit()


def _login_elevated(client, session: Session, username: str, password: str = PASSWORD) -> str:
    resp = client.post(f"{API}/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    raw = client.cookies.get(SESSION_COOKIE_NAME)
    assert raw
    row = session.exec(
        select(AuthSession).where(AuthSession.token_digest == token_digest(raw))
    ).one()
    row.assurance_level = ASSURANCE_TOTP
    row.assurance_expires_at = utc_now() + timedelta(hours=1)
    session.add(row)
    session.commit()
    return resp.json()["csrf_token"]


def test_self_service_stub_routes_removed(client):
    assert (
        client.post(f"{API}/auth/password/reset-request", json={"username": "x"}).status_code == 404
    )
    assert (
        client.post(
            f"{API}/auth/password/reset-confirm",
            json={"token": "t", "new_password": NEW_PASSWORD},
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"{API}/auth/invitations/accept",
            json={"token": "t", "password": NEW_PASSWORD},
        ).status_code
        == 404
    )


def test_admin_reset_requires_totp_step_up(client, session, monkeypatch):
    monkeypatch.setattr(privileged_assurance, "TOTP_ENFORCEMENT_ENABLED", True)
    admin = _make_user(session, "reset.admin")
    _assign(session, admin, Role.NATIONAL_ADMIN)
    target = _make_user(session, "reset.target")
    resp = client.post(f"{API}/auth/login", json={"username": admin.username, "password": PASSWORD})
    assert resp.status_code == 200
    csrf = resp.json()["csrf_token"]

    denied = client.post(
        f"{API}/users/{target.id}/password",
        headers={"x-csrf-token": csrf},
        json={"new_password": NEW_PASSWORD},
    )
    assert denied.status_code == 403
    assert "TOTP" in denied.json()["detail"]


def test_admin_reset_denial_evidence_is_coalesced(client, session):
    admin = _make_user(session, "reset.denied-admin")
    target = _make_user(session, "reset.denied-target")
    second_target = _make_user(session, "reset.denied-second-target")
    login = client.post(
        f"{API}/auth/login", json={"username": admin.username, "password": PASSWORD}
    )
    assert login.status_code == 200
    headers = {"x-csrf-token": login.json()["csrf_token"]}

    first = client.post(
        f"{API}/users/{target.id}/password",
        headers=headers,
        json={"new_password": NEW_PASSWORD},
    )
    second = client.post(
        f"{API}/users/{second_target.id}/password",
        headers=headers,
        json={"new_password": NEW_PASSWORD},
    )

    assert first.status_code == 403
    assert second.status_code == 403
    audits = session.exec(
        select(AuditLog).where(
            AuditLog.entity_id == target.id,
            AuditLog.action == "user.password_reset.denied",
        )
    ).all()
    assert len(audits) == 1


def test_admin_reset_allows_password_session_while_totp_paused(client, session):
    assert privileged_assurance.TOTP_ENFORCEMENT_ENABLED is False
    admin = _make_user(session, "reset.password-only")
    _assign(session, admin, Role.NATIONAL_ADMIN)
    target = _make_user(session, "reset.password-only-target")
    login = client.post(
        f"{API}/auth/login",
        json={"username": admin.username, "password": PASSWORD},
    )
    assert login.status_code == 200
    raw_token = client.cookies.get(SESSION_COOKIE_NAME)
    assert raw_token
    auth_session = session.exec(
        select(AuthSession).where(AuthSession.token_digest == token_digest(raw_token))
    ).one()
    assert auth_session.assurance_level == ASSURANCE_PASSWORD

    reset = client.post(
        f"{API}/users/{target.id}/password",
        headers={"x-csrf-token": login.json()["csrf_token"]},
        json={"new_password": NEW_PASSWORD},
    )

    assert reset.status_code == 200, reset.text


def test_admin_reset_sets_password_revokes_sessions_and_audits(client, session):
    admin = _make_user(session, "reset.admin2")
    _assign(session, admin, Role.NATIONAL_ADMIN)
    target = _make_user(session, "reset.target2")
    _assign(session, target, Role.NATIONAL_VIEWER)

    # Create a durable target session row, then reset via elevated admin.
    target_login = client.post(
        f"{API}/auth/login", json={"username": target.username, "password": PASSWORD}
    )
    assert target_login.status_code == 200
    target_token = client.cookies.get(SESSION_COOKIE_NAME)
    assert target_token
    target_digest = token_digest(target_token)

    client.cookies.clear()
    csrf = _login_elevated(client, session, admin.username)
    before = session.get(User, target.id)
    assert before is not None
    version_before = before.security_version

    reset = client.post(
        f"{API}/users/{target.id}/password",
        headers={"x-csrf-token": csrf},
        json={"new_password": NEW_PASSWORD},
    )
    assert reset.status_code == 200, reset.text
    assert reset.json()["status"] == "ok"

    session.expire_all()
    after = session.get(User, target.id)
    assert after is not None
    assert after.security_version == version_before + 1

    target_session = session.exec(
        select(AuthSession).where(AuthSession.token_digest == target_digest)
    ).one()
    assert target_session.revoked_at is not None

    assert (
        client.post(
            f"{API}/auth/login",
            json={"username": target.username, "password": PASSWORD},
        ).status_code
        == 401
    )
    ok = client.post(
        f"{API}/auth/login",
        json={"username": target.username, "password": NEW_PASSWORD},
    )
    assert ok.status_code == 200, ok.text

    audits = session.exec(
        select(AuditLog).where(
            AuditLog.entity_id == target.id,
            AuditLog.action == "user.password_reset",
        )
    ).all()
    assert len(audits) == 1
    assert audits[0].created_by == admin.id


def test_admin_reset_missing_user_is_404(client, session):
    admin = _make_user(session, "reset.admin3")
    _assign(session, admin, Role.NATIONAL_ADMIN)
    csrf = _login_elevated(client, session, admin.username)
    resp = client.post(
        f"{API}/users/00000000-0000-7000-8000-000000000099/password",
        headers={"x-csrf-token": csrf},
        json={"new_password": NEW_PASSWORD},
    )
    assert resp.status_code == 404
