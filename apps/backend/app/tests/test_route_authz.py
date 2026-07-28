"""Smoke tests for route-level authorization (Phase B).

One 403 (deny) per route group + happy paths, plus per-row centre isolation.
The permission gate runs before the handler, so deny tests are independent of
the (MySQL-flavoured) handler bodies; happy-path assertions use endpoints whose
read path is SQLite-safe with empty data.
"""

from __future__ import annotations

import pytest
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole

API = "/api/v1"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]

# Representative protected GET per router group → all require *some* permission.
GROUP_ENDPOINTS = [
    f"{API}/centres",
    f"{API}/members",
    f"{API}/families",
    f"{API}/sevadars",
    f"{API}/seva-areas",
    f"{API}/waitlist",
    f"{API}/rotation/cycles",
    f"{API}/users",
]


def _make_user(session: Session, email: str = "u@sims.org.au") -> User:
    user = User(username=email.split("@", 1)[0], email=email)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _assign(session: Session, user: User, role: Role, *, centre_id: str | None = None) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).first()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def _make_centre(session: Session, code: str, name: str) -> Centre:
    centre = Centre(name=name, code=code)
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


# ---------------------------------------------------------------------------
# Deny: an unscoped user (the Phase C signup default: VIEWER @ NULL) gets 403
# everywhere — the "pending role assignment" state.
# ---------------------------------------------------------------------------


def test_unscoped_user_is_denied_every_group(authz_client, session):
    user = _make_user(session, "nobody@sims.org.au")
    _assign(session, user, Role.VIEWER, centre_id=None)  # no scope → no permissions
    authz_client.set_user(user)
    for url in GROUP_ENDPOINTS:
        resp = authz_client.get(url)
        assert resp.status_code == 403, f"{url} should be 403, got {resp.status_code}"


# ---------------------------------------------------------------------------
# Allow: a national admin reads every group (200, not 403).
# ---------------------------------------------------------------------------


def test_national_admin_reads_every_group(authz_client, session):
    user = _make_user(session, "admin@sims.org.au")
    _assign(session, user, Role.NATIONAL_ADMIN, centre_id=None)
    authz_client.set_user(user)
    for url in GROUP_ENDPOINTS:
        resp = authz_client.get(url)
        assert resp.status_code == 200, f"{url} -> {resp.status_code}: {resp.text[:200]}"


# ---------------------------------------------------------------------------
# Write permission: a read-only viewer cannot create.
# ---------------------------------------------------------------------------


def test_viewer_cannot_write_but_admin_can(authz_client, session):
    centre = _make_centre(session, "C1", "Centre One")
    viewer = _make_user(session, "viewer@sims.org.au")
    _assign(session, viewer, Role.NATIONAL_VIEWER, centre_id=None)  # all .read, no write
    authz_client.set_user(viewer)

    # centre.read works...
    assert authz_client.get(f"{API}/centres/{centre.id}").status_code == 200
    # ...but centre.write is denied.
    resp = authz_client.post(f"{API}/centres", json={"name": "New", "code": "NEW"})
    assert resp.status_code == 403

    admin = _make_user(session, "natadmin@sims.org.au")
    _assign(session, admin, Role.NATIONAL_ADMIN, centre_id=None)
    authz_client.set_user(admin)
    resp = authz_client.post(f"{API}/centres", json={"name": "New", "code": "NEW"})
    assert resp.status_code == 201, resp.text


# ---------------------------------------------------------------------------
# Per-row centre isolation: a CENTRE_ADMIN of X cannot touch centre Y.
# ---------------------------------------------------------------------------


def test_centre_admin_isolated_to_own_centre(authz_client, session):
    centre_x = _make_centre(session, "CX", "Centre X")
    centre_y = _make_centre(session, "CY", "Centre Y")
    user = _make_user(session, "cadmin@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre_id=centre_x.id)
    authz_client.set_user(user)

    assert authz_client.get(f"{API}/centres/{centre_x.id}").status_code == 200
    assert authz_client.get(f"{API}/centres/{centre_y.id}").status_code == 403


def test_centre_list_is_scoped(authz_client, session):
    centre_x = _make_centre(session, "SX", "Scoped X")
    _make_centre(session, "SY", "Scoped Y")
    user = _make_user(session, "scoped@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre_id=centre_x.id)
    authz_client.set_user(user)

    resp = authz_client.get(f"{API}/centres")
    assert resp.status_code == 200
    ids = {c["id"] for c in resp.json()}
    assert ids == {centre_x.id}  # centre Y is filtered out


# ---------------------------------------------------------------------------
# The user picker accepts the OR-of-permissions gate (coordinator can load it
# via waitlist.write even without user.read).
# ---------------------------------------------------------------------------


def test_user_picker_allows_coordinator(authz_client, session):
    centre = _make_centre(session, "CP", "Picker Centre")
    coordinator = _make_user(session, "coord@sims.org.au")
    _assign(session, coordinator, Role.COORDINATOR, centre_id=centre.id)
    authz_client.set_user(coordinator)
    assert authz_client.get(f"{API}/users").status_code == 200
