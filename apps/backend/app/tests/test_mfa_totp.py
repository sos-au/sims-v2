"""Plan 16 Package 1 — TOTP enrolment, challenge, replay, privileged gates."""

from __future__ import annotations

import pytest
from sqlmodel import Session, select

from app.models.role_enum import Role
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services import mfa_totp, privileged_assurance
from app.services.local_auth import ensure_local_credential
from app.services.mfa_totp import ASSURANCE_PASSWORD, ASSURANCE_TOTP, totp_code

API = "/api/v1"
PASSWORD = "valid passphrase 123"
pytestmark = pytest.mark.integration


@pytest.fixture
def session(migrated_session):
    return migrated_session


@pytest.fixture
def client(migrated_client):
    return migrated_client


def _make_user(session: Session, username: str) -> User:
    user = User(username=username.strip().casefold())
    session.add(user)
    session.flush()
    ensure_local_credential(session, user, PASSWORD)
    session.commit()
    session.refresh(user)
    return user


def _assign(session: Session, user: User, role: Role, *, centre_id: str | None = None) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def _login(client, username: str) -> str:
    resp = client.post(f"{API}/auth/login", json={"username": username, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    return resp.json()["csrf_token"]


def _csrf_headers(csrf: str) -> dict[str, str]:
    return {"x-csrf-token": csrf}


def _enrol_and_confirm(client, csrf: str, *, counter: int = 1_000) -> tuple[str, list[str]]:
    begin = client.post(f"{API}/auth/mfa/enrol/begin", headers=_csrf_headers(csrf), json={})
    assert begin.status_code == 200, begin.text
    secret = begin.json()["secret"]
    confirm = client.post(
        f"{API}/auth/mfa/enrol/confirm",
        headers=_csrf_headers(csrf),
        json={"code": totp_code(secret, counter=counter)},
    )
    assert confirm.status_code == 200, confirm.text
    return secret, confirm.json()["recovery_codes"]


@pytest.fixture
def freeze_totp(monkeypatch):
    """Pin TOTP counter so enrol/challenge can advance deterministically."""
    state = {"counter": 1_000}

    def _counter(for_time: float | None = None) -> int:
        _ = for_time
        return state["counter"]

    monkeypatch.setattr(mfa_totp, "_totp_counter", _counter)

    def advance(n: int = 1) -> int:
        state["counter"] += n
        return state["counter"]

    return advance


def test_privileged_create_user_denied_without_totp_step_up(client, session, monkeypatch):
    monkeypatch.setattr(privileged_assurance, "TOTP_ENFORCEMENT_ENABLED", True)
    admin = _make_user(session, "admin-no-step")
    _assign(session, admin, Role.NATIONAL_ADMIN)
    csrf = _login(client, admin.username)

    resp = client.post(
        f"{API}/users",
        headers=_csrf_headers(csrf),
        json={"username": "blocked.user", "password": "fresh account passphrase 123"},
    )
    assert resp.status_code == 403
    assert "TOTP" in resp.json()["detail"]


def test_enrol_confirm_challenge_replay_and_privileged_success(client, session, freeze_totp):
    admin = _make_user(session, "admin-mfa")
    _assign(session, admin, Role.NATIONAL_ADMIN)
    csrf = _login(client, admin.username)

    status = client.get(f"{API}/auth/mfa/status")
    assert status.status_code == 200
    assert status.json() == {
        "enrolled": False,
        "confirmed": False,
        "assurance_level": ASSURANCE_PASSWORD,
    }

    secret, recovery_codes = _enrol_and_confirm(client, csrf)
    assert len(recovery_codes) == 8

    replay = client.post(
        f"{API}/auth/mfa/challenge",
        headers=_csrf_headers(csrf),
        json={"code": totp_code(secret, counter=1_000)},
    )
    assert replay.status_code == 400
    assert replay.json()["detail"] == "replay"

    freeze_totp(1)
    ok = client.post(
        f"{API}/auth/mfa/challenge",
        headers=_csrf_headers(csrf),
        json={"code": totp_code(secret, counter=1_001)},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["assurance_level"] == ASSURANCE_TOTP

    created = client.post(
        f"{API}/users",
        headers=_csrf_headers(csrf),
        json={"username": "elevated.user", "password": "fresh account passphrase 123"},
    )
    assert created.status_code == 201, created.text


def test_recovery_code_elevates_once(client, session, freeze_totp):
    admin = _make_user(session, "admin-recovery")
    _assign(session, admin, Role.NATIONAL_ADMIN)
    csrf = _login(client, admin.username)
    _, recovery_codes = _enrol_and_confirm(client, csrf)

    first = client.post(
        f"{API}/auth/mfa/challenge",
        headers=_csrf_headers(csrf),
        json={"code": recovery_codes[0]},
    )
    assert first.status_code == 200
    assert first.json()["assurance_level"] == ASSURANCE_TOTP

    client.post(f"{API}/auth/logout", headers=_csrf_headers(csrf))
    csrf = _login(client, admin.username)
    reused = client.post(
        f"{API}/auth/mfa/challenge",
        headers=_csrf_headers(csrf),
        json={"code": recovery_codes[0]},
    )
    assert reused.status_code == 400


def test_factor_change_requires_current_assurance_and_code(client, session, freeze_totp):
    admin = _make_user(session, "admin-reenrol")
    _assign(session, admin, Role.NATIONAL_ADMIN)
    csrf = _login(client, admin.username)
    secret, recovery_codes = _enrol_and_confirm(client, csrf)

    denied = client.post(f"{API}/auth/mfa/enrol/begin", headers=_csrf_headers(csrf), json={})
    assert denied.status_code == 400

    # Recovery elevates without consuming the next TOTP counter.
    step = client.post(
        f"{API}/auth/mfa/challenge",
        headers=_csrf_headers(csrf),
        json={"code": recovery_codes[0]},
    )
    assert step.status_code == 200, step.text

    no_code = client.post(f"{API}/auth/mfa/enrol/begin", headers=_csrf_headers(csrf), json={})
    assert no_code.status_code == 400

    freeze_totp(1)
    begin = client.post(
        f"{API}/auth/mfa/enrol/begin",
        headers=_csrf_headers(csrf),
        json={"current_code": totp_code(secret, counter=1_001)},
    )
    assert begin.status_code == 200, begin.text
    new_secret = begin.json()["secret"]
    freeze_totp(1)
    confirm = client.post(
        f"{API}/auth/mfa/enrol/confirm",
        headers=_csrf_headers(csrf),
        json={"code": totp_code(new_secret, counter=1_002)},
    )
    assert confirm.status_code == 200, confirm.text


def test_security_version_bump_revokes_elevated_session(client, session, freeze_totp):
    admin = _make_user(session, "admin-secver")
    _assign(session, admin, Role.NATIONAL_ADMIN)
    csrf = _login(client, admin.username)
    secret, _ = _enrol_and_confirm(client, csrf)
    freeze_totp(1)
    step = client.post(
        f"{API}/auth/mfa/challenge",
        headers=_csrf_headers(csrf),
        json={"code": totp_code(secret, counter=1_001)},
    )
    assert step.status_code == 200, step.text

    admin.security_version += 1
    session.add(admin)
    session.commit()

    denied = client.post(
        f"{API}/users",
        headers=_csrf_headers(csrf),
        json={"username": "after.bump", "password": "fresh account passphrase 123"},
    )
    assert denied.status_code == 401
