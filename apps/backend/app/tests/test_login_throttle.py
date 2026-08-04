"""Plan 16 Package 2 — durable login abuse throttling."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlmodel import Session, select

from app.core.time import utc_now
from app.models.login_throttle import LoginThrottle
from app.models.role_enum import Role
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services import local_auth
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


def _make_user(session: Session, username: str) -> User:
    user = User(username=username.strip().casefold())
    session.add(user)
    session.flush()
    ensure_local_credential(session, user, PASSWORD)
    session.commit()
    session.refresh(user)
    return user


def _assign(session: Session, user: User, role: Role) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=None))
    session.commit()


def test_five_failures_then_429_generic(client, session):
    user = _make_user(session, "throttle.user")
    _assign(session, user, Role.NATIONAL_VIEWER)
    for _ in range(5):
        resp = client.post(
            f"{API}/auth/login",
            json={"username": user.username, "password": "wrong passphrase here"},
        )
        assert resp.status_code == 401
        assert resp.json()["detail"] == "Invalid username or password."

    locked = client.post(
        f"{API}/auth/login",
        json={"username": user.username, "password": "wrong passphrase here"},
    )
    assert locked.status_code == 429
    assert locked.json()["detail"] == "Try later."

    still = client.post(
        f"{API}/auth/login",
        json={"username": user.username, "password": PASSWORD},
    )
    assert still.status_code == 429
    assert still.json()["detail"] == "Try later."


def test_unknown_username_uses_same_429_contract(client, session):
    for _ in range(5):
        assert (
            client.post(
                f"{API}/auth/login",
                json={"username": "missing.user", "password": "wrong passphrase here"},
            ).status_code
            == 401
        )
    locked = client.post(
        f"{API}/auth/login",
        json={"username": "missing.user", "password": "wrong passphrase here"},
    )
    assert locked.status_code == 429
    assert locked.json()["detail"] == "Try later."


def test_throttle_survives_process_restart_via_db(session):
    now = utc_now()
    session.add(
        LoginThrottle(
            throttle_key="restart.user|fp-a",
            username="restart.user",
            source_fingerprint="fp-a",
            window_started_at=now,
            attempt_count=5,
            locked_until=now + timedelta(minutes=15),
        )
    )
    session.commit()

    with pytest.raises(local_auth.RateLimitError):
        local_auth.login(
            session,
            username="restart.user",
            password="anything long enough",
            source_fingerprint="fp-a",
        )


def test_lock_expires_and_allows_login(client, session):
    user = _make_user(session, "expire.user")
    _assign(session, user, Role.NATIONAL_VIEWER)
    past = utc_now() - timedelta(minutes=20)
    session.add(
        LoginThrottle(
            throttle_key=f"{user.username}|testclient",
            username=user.username,
            source_fingerprint="testclient",
            window_started_at=past,
            attempt_count=5,
            locked_until=past + timedelta(minutes=15),
        )
    )
    session.commit()

    # Starlette TestClient reports client host as "testclient".
    ok = client.post(
        f"{API}/auth/login",
        json={"username": user.username, "password": PASSWORD},
    )
    assert ok.status_code == 200, ok.text


def test_source_fingerprint_isolates_buckets(session):
    user = _make_user(session, "fp.user")
    _assign(session, user, Role.NATIONAL_VIEWER)

    for _ in range(5):
        with pytest.raises(local_auth.AuthError):
            local_auth.login(
                session,
                username=user.username,
                password="wrong passphrase here",
                source_fingerprint="client-a",
            )
    with pytest.raises(local_auth.RateLimitError):
        local_auth.login(
            session,
            username=user.username,
            password="wrong passphrase here",
            source_fingerprint="client-a",
        )

    with pytest.raises(local_auth.AuthError):
        local_auth.login(
            session,
            username=user.username,
            password="wrong passphrase here",
            source_fingerprint="client-b",
        )
    result = local_auth.login(
        session,
        username=user.username,
        password=PASSWORD,
        source_fingerprint="client-b",
    )
    assert result.user.id == user.id


def test_bounded_table_growth(session):
    now = utc_now()
    for i in range(local_auth.LOGIN_THROTTLE_MAX_ROWS + 25):
        session.add(
            LoginThrottle(
                throttle_key=f"user{i}|fp",
                username=f"user{i}",
                source_fingerprint="fp",
                window_started_at=now,
                attempt_count=1,
                locked_until=None,
            )
        )
    session.commit()
    local_auth.prune_login_throttle(session)
    session.commit()
    remaining = session.exec(select(LoginThrottle)).all()
    assert len(remaining) <= local_auth.LOGIN_THROTTLE_MAX_ROWS
