"""Tests for Phase C — user provisioning, /me, and role assignment endpoints."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json

from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole

API = "/api/v1"


def _make_user(session: Session, email: str) -> User:
    user = User(clerk_user_id=f"clerk_{email}", email=email)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _assign(session: Session, user: User, role: Role, *, centre_id: str | None = None) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).first()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def _make_centre(session: Session, code: str) -> Centre:
    c = Centre(name=f"Centre {code}", code=code)
    session.add(c)
    session.commit()
    session.refresh(c)
    return c


# ---------------------------------------------------------------------------
# Webhook
# ---------------------------------------------------------------------------


def _svix_headers(secret: str, body: bytes, svix_id="msg_1", ts="1700000000") -> dict:
    key = base64.b64decode(secret.split("_", 1)[1])
    signed = f"{svix_id}.{ts}.".encode() + body
    sig = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()
    return {"svix-id": svix_id, "svix-timestamp": ts, "svix-signature": f"v1,{sig}"}


def test_webhook_creates_user_with_default_viewer_no_scope(client, session):
    # No webhook secret configured + APP_ENV=development → unsigned accepted.
    payload = {
        "type": "user.created",
        "data": {
            "id": "user_abc",
            "email_addresses": [{"id": "e1", "email_address": "new@sims.org.au"}],
            "primary_email_address_id": "e1",
            "first_name": "New",
            "last_name": "Joiner",
        },
    }
    resp = client.post(f"{API}/users/sync", json=payload)
    assert resp.status_code == 200, resp.text
    assert resp.json()["action"] == "created"
    assert resp.json()["default_role"] == "VIEWER"

    user = session.exec(select(User).where(User.clerk_user_id == "user_abc")).first()
    assert user is not None and user.email == "new@sims.org.au"
    ucr = session.exec(select(UserCentreRole).where(UserCentreRole.user_id == user.id)).first()
    assert ucr is not None and ucr.centre_id is None  # default role, no scope


def test_webhook_is_idempotent_and_updates(client, session):
    payload = {
        "type": "user.created",
        "data": {
            "id": "user_dup",
            "email_addresses": [{"id": "e1", "email_address": "a@sims.org.au"}],
            "primary_email_address_id": "e1",
        },
    }
    client.post(f"{API}/users/sync", json=payload)
    payload["type"] = "user.updated"
    payload["data"]["first_name"] = "Renamed"
    resp = client.post(f"{API}/users/sync", json=payload)
    assert resp.json()["action"] == "updated"

    users = session.exec(select(User).where(User.clerk_user_id == "user_dup")).all()
    assert len(users) == 1 and users[0].first_name == "Renamed"
    # Default role granted once, not duplicated on update.
    ucrs = session.exec(select(UserCentreRole).where(UserCentreRole.user_id == users[0].id)).all()
    assert len(ucrs) == 1


def test_webhook_rejects_bad_signature(client, session, monkeypatch):
    from app.core import config

    monkeypatch.setattr(
        config.settings, "CLERK_WEBHOOK_SECRET", "whsec_" + base64.b64encode(b"secret-key").decode()
    )
    body = json.dumps({"type": "user.created", "data": {"id": "x"}}).encode()
    resp = client.post(
        f"{API}/users/sync",
        content=body,
        headers={"svix-id": "m", "svix-timestamp": "1", "svix-signature": "v1,deadbeef"},
    )
    assert resp.status_code == 401


def test_webhook_accepts_valid_signature(client, session, monkeypatch):
    from app.core import config

    secret = "whsec_" + base64.b64encode(b"secret-key").decode()
    monkeypatch.setattr(config.settings, "CLERK_WEBHOOK_SECRET", secret)
    body = json.dumps(
        {
            "type": "user.created",
            "data": {
                "id": "user_signed",
                "email_addresses": [{"id": "e1", "email_address": "signed@sims.org.au"}],
                "primary_email_address_id": "e1",
            },
        }
    ).encode()
    resp = client.post(f"{API}/users/sync", content=body, headers=_svix_headers(secret, body))
    assert resp.status_code == 200, resp.text
    assert resp.json()["action"] == "created"


# ---------------------------------------------------------------------------
# /me
# ---------------------------------------------------------------------------


def test_me_returns_roles_permissions_and_centres(client, session):
    centre = _make_centre(session, "ME")
    user = _make_user(session, "me@sims.org.au")
    _assign(session, user, Role.COORDINATOR, centre_id=centre.id)
    client.set_user(user)

    resp = client.get(f"{API}/users/me")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["email"] == "me@sims.org.au"
    assert data["roles"] == ["COORDINATOR"]
    assert data["centre_ids"] == [centre.id]
    assert data["is_national"] is False
    assert "sevadar.write" in data["permissions"]


def test_me_for_unscoped_user_is_empty(client, session):
    user = _make_user(session, "pending@sims.org.au")
    _assign(session, user, Role.VIEWER, centre_id=None)  # signup default
    client.set_user(user)
    data = client.get(f"{API}/users/me").json()
    assert data["permissions"] == [] and data["centre_ids"] == []


# ---------------------------------------------------------------------------
# Role assignment endpoints
# ---------------------------------------------------------------------------


def test_assign_and_revoke_role_as_national_admin(client, session):
    centre = _make_centre(session, "RA")
    admin = _make_user(session, "admin@sims.org.au")
    _assign(session, admin, Role.NATIONAL_ADMIN, centre_id=None)
    target = _make_user(session, "target@sims.org.au")
    client.set_user(admin)

    resp = client.post(
        f"{API}/users/{target.id}/roles",
        json={"role_name": "CENTRE_ADMIN", "centre_id": centre.id},
    )
    assert resp.status_code == 201, resp.text
    assignment_id = resp.json()["id"]
    assert resp.json()["role_name"] == "CENTRE_ADMIN"
    assert resp.json()["centre_id"] == centre.id

    roles = client.get(f"{API}/users/{target.id}/roles").json()
    assert len(roles) == 1

    resp = client.delete(f"{API}/users/{target.id}/roles/{assignment_id}")
    assert resp.status_code == 200
    assert client.get(f"{API}/users/{target.id}/roles").json() == []


def test_coordinator_cannot_assign_roles(client, session):
    centre = _make_centre(session, "NC")
    coord = _make_user(session, "coord@sims.org.au")
    _assign(session, coord, Role.COORDINATOR, centre_id=centre.id)  # no role.assign
    target = _make_user(session, "t2@sims.org.au")
    client.set_user(coord)
    resp = client.post(
        f"{API}/users/{target.id}/roles", json={"role_name": "VIEWER", "centre_id": centre.id}
    )
    assert resp.status_code == 403


def test_bootstrap_grants_national_admin_on_create(client, session, monkeypatch):
    from app.core import config

    monkeypatch.setattr(config.settings, "BOOTSTRAP_ADMIN_EMAILS", "Founder@sims.org.au")
    payload = {
        "type": "user.created",
        "data": {
            "id": "user_founder",
            "email_addresses": [{"id": "e1", "email_address": "founder@sims.org.au"}],
            "primary_email_address_id": "e1",
        },
    }
    resp = client.post(f"{API}/users/sync", json=payload)
    assert resp.status_code == 200, resp.text
    assert resp.json()["default_role"] == "NATIONAL_ADMIN"
    assert resp.json()["bootstrapped"] is True

    user = session.exec(select(User).where(User.clerk_user_id == "user_founder")).first()
    ucrs = session.exec(select(UserCentreRole).where(UserCentreRole.user_id == user.id)).all()
    assert len(ucrs) == 1 and ucrs[0].centre_id is None and ucrs[0].expires_at is None
    role = session.get(RoleModel, ucrs[0].role_id)
    assert role.name == "NATIONAL_ADMIN"


def test_non_bootstrap_email_gets_default_viewer(client, session, monkeypatch):
    from app.core import config

    monkeypatch.setattr(config.settings, "BOOTSTRAP_ADMIN_EMAILS", "someone-else@sims.org.au")
    payload = {
        "type": "user.created",
        "data": {
            "id": "user_plain",
            "email_addresses": [{"id": "e1", "email_address": "plain@sims.org.au"}],
            "primary_email_address_id": "e1",
        },
    }
    resp = client.post(f"{API}/users/sync", json=payload)
    assert resp.json()["default_role"] == "VIEWER"


def test_grant_national_admin_is_idempotent(client, session):
    from app.services.auth import grant_national_admin

    user = _make_user(session, "idem@sims.org.au")
    assert grant_national_admin(session, user) is True  # first grant
    assert grant_national_admin(session, user) is False  # already has a role → no-op
    ucrs = session.exec(select(UserCentreRole).where(UserCentreRole.user_id == user.id)).all()
    assert len(ucrs) == 1  # not duplicated


def test_bootstrap_skips_user_with_existing_roles(client, session, monkeypatch):
    from app.core import config
    from app.services.auth import maybe_bootstrap_admin

    monkeypatch.setattr(config.settings, "BOOTSTRAP_ADMIN_EMAILS", "exists@sims.org.au")
    centre = _make_centre(session, "EX")
    user = _make_user(session, "exists@sims.org.au")
    _assign(session, user, Role.VIEWER, centre_id=centre.id)  # already has a role
    assert maybe_bootstrap_admin(session, user) is False  # not re-granted


def test_centre_admin_cannot_assign_national_or_other_centre(client, session):
    centre_x = _make_centre(session, "AX")
    centre_y = _make_centre(session, "AY")
    cadmin = _make_user(session, "cadmin@sims.org.au")
    _assign(session, cadmin, Role.CENTRE_ADMIN, centre_id=centre_x.id)  # has role.assign
    target = _make_user(session, "t3@sims.org.au")
    client.set_user(cadmin)

    # Cannot grant a national role.
    resp = client.post(f"{API}/users/{target.id}/roles", json={"role_name": "NATIONAL_ADMIN"})
    assert resp.status_code == 403

    # Cannot grant within another centre.
    resp = client.post(
        f"{API}/users/{target.id}/roles", json={"role_name": "VIEWER", "centre_id": centre_y.id}
    )
    assert resp.status_code == 403

    # Can grant a scoped role within their own centre.
    resp = client.post(
        f"{API}/users/{target.id}/roles", json={"role_name": "VIEWER", "centre_id": centre_x.id}
    )
    assert resp.status_code == 201, resp.text
