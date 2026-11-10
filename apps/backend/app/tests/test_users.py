"""User provisioning, /me and role assignment endpoints."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlmodel import Session, select

from app.core.time import utc_now
from app.models.audit_log import AuditLog
from app.models.centre import Centre, CentreHierarchyRole
from app.models.role_enum import Role
from app.models.user import Permission, RolePermission, User, UserCentreRole
from app.models.user import Role as RoleModel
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


def _make_custom_role(
    session: Session, name: str, centre_id: str, permission_code: str
) -> RoleModel:
    role = RoleModel(
        name=name,
        label=name,
        label_key=name.casefold(),
        description=f"Test role for {permission_code}.",
        is_system=False,
        is_national=False,
        owner_centre_id=centre_id,
    )
    session.add(role)
    session.flush()
    permission = session.exec(select(Permission).where(Permission.code == permission_code)).one()
    session.add(RolePermission(role_id=role.id, permission_id=permission.id))
    session.commit()
    session.refresh(role)
    return role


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


def test_me_returns_roles_permissions_and_centres(client, session, configure_database_centre):
    centre = _make_centre(session, "ME")
    configure_database_centre(session, centre.id)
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
    assert data["database_centre_id"] == centre.id
    assert data["database_centre_timezone"] == centre.timezone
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
    assert [(role.name, assignment.centre_id) for assignment, role in rows] == [
        ("VIEWER", centre.id)
    ]


def test_assign_and_revoke_role_as_national_admin(client, session):
    centre = _make_centre(session, "RA")
    admin = _make_user(session, "admin2")
    _assign(session, admin, Role.NATIONAL_ADMIN, centre_id=None)
    target = _make_user(session, "target")
    csrf = _login(client, session, admin.username)

    resp = client.post(
        f"{API}/users/{target.id}/roles",
        json={
            "role_name": "CENTRE_ADMIN",
            "centre_id": centre.id,
            "reason": "Provide centre administration cover.",
        },
        headers={"x-csrf-token": csrf},
    )
    assert resp.status_code == 201, resp.text
    assignment_id = resp.json()["id"]
    assert resp.json()["role_name"] == "CENTRE_ADMIN"
    assert resp.json()["centre_id"] == centre.id

    roles = client.get(f"{API}/users/{target.id}/roles", params={"limit": 200, "offset": 0}).json()
    assert len(roles["items"]) == 1

    resp = client.request(
        "DELETE",
        f"{API}/users/{target.id}/roles/{assignment_id}",
        headers={"x-csrf-token": csrf},
    )
    assert resp.status_code == 200
    assert (
        client.get(f"{API}/users/{target.id}/roles", params={"limit": 200, "offset": 0}).json()[
            "items"
        ]
        == []
    )


def test_user_cannot_revoke_own_access(client, session):
    admin = _make_user(session, "self-revoke.admin")
    _assign(session, admin, Role.NATIONAL_ADMIN)
    csrf = _login(client, session, admin.username)
    assignment = session.exec(
        select(UserCentreRole)
        .join(RoleModel, RoleModel.id == UserCentreRole.role_id)
        .where(UserCentreRole.user_id == admin.id, RoleModel.name == Role.NATIONAL_ADMIN.value)
    ).one()

    response = client.request(
        "DELETE",
        f"{API}/users/{admin.id}/roles/{assignment.id}",
        headers={"x-csrf-token": csrf},
        json={"reason": "Attempt to remove my own access."},
    )

    assert response.status_code == 403, response.text
    session.refresh(assignment)
    assert assignment.revoked_at is None


def test_user_cannot_assign_own_access(client, session):
    admin = _make_user(session, "self.assign.admin")
    _assign(session, admin, Role.NATIONAL_ADMIN)
    csrf = _login(client, session, admin.username)

    response = client.post(
        f"{API}/users/{admin.id}/roles",
        headers={"x-csrf-token": csrf},
        json={"role_name": Role.VIEWER.value, "reason": "Self assignment test."},
    )

    assert response.status_code == 403, response.text


def test_user_directory_keeps_picker_identity_minimal(client, session):
    admin = _make_user(session, "directory.admin")
    _assign(session, admin, Role.NATIONAL_ADMIN)
    target = _make_user(session, "directory.target")
    target.first_name = "Directory"
    target.last_name = "Target"
    target.email = "directory@example.test"
    session.add(target)
    session.commit()
    _login(client, session, admin.username)

    picker = client.get(f"{API}/users")
    directory = client.get(f"{API}/users/directory")

    assert picker.status_code == 200, picker.text
    assert directory.status_code == 200, directory.text
    assert {"id", "name"} == set(picker.json()[0])
    directory_target = next(item for item in directory.json() if item["id"] == target.id)
    assert directory_target["username"] == target.username
    assert directory_target["email"] == target.email


def test_user_picker_scopes_users_to_requested_centre(client, session):
    centre_a = _make_centre(session, "PICKER-A")
    centre_b = _make_centre(session, "PICKER-B")
    admin = _make_user(session, "picker.admin")
    _assign(session, admin, Role.NATIONAL_ADMIN)
    target_a = _make_user(session, "picker.target.a")
    target_b = _make_user(session, "picker.target.b")
    _assign(session, target_a, Role.CENTRE_ADMIN, centre_id=centre_a.id)
    _assign(session, target_b, Role.VIEWER, centre_id=centre_b.id)
    _login(client, session, admin.username)

    response = client.get(f"{API}/users", params={"centre_id": centre_a.id})

    assert response.status_code == 200, response.text
    returned_ids = {item["id"] for item in response.json()}
    assert target_a.id in returned_ids
    assert target_b.id not in returned_ids


def test_user_picker_includes_parent_scoped_callers_for_child_centre(client, session):
    parent = _make_centre(session, "PICKER-PARENT")
    child = _make_centre(session, "PICKER-CHILD")
    child.parent_centre_id = parent.id
    session.add(child)
    session.commit()
    admin = _make_user(session, "picker.inherited.admin")
    _assign(session, admin, Role.NATIONAL_ADMIN)
    target = _make_user(session, "picker.inherited.target")
    _assign(session, target, Role.CENTRE_ADMIN, centre_id=parent.id)
    _login(client, session, admin.username)

    response = client.get(f"{API}/users", params={"centre_id": child.id})

    assert response.status_code == 200, response.text
    assert target.id in {item["id"] for item in response.json()}


def test_global_user_picker_excludes_users_without_waitlist_write(client, session):
    admin = _make_user(session, "global.picker.admin")
    _assign(session, admin, Role.NATIONAL_ADMIN)
    target = _make_user(session, "global.picker.target")
    _login(client, session, admin.username)

    response = client.get(f"{API}/users")

    assert response.status_code == 200, response.text
    assert target.id not in {item["id"] for item in response.json()}


def test_user_picker_default_is_bounded_with_next_page_metadata(client, session):
    centre = _make_centre(session, "PICKER-LARGE")
    admin = _make_user(session, "large.picker.admin")
    _assign(session, admin, Role.NATIONAL_ADMIN)
    role = session.exec(select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)).one()
    targets = [User(username=f"large-picker-{index}") for index in range(501)]
    session.add_all(targets)
    session.flush()
    session.add_all(
        [UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre.id) for user in targets]
    )
    session.commit()
    _login(client, session, admin.username)

    response = client.get(f"{API}/users")

    assert response.status_code == 200, response.text
    assert len(response.json()) == 500
    assert response.headers["x-has-next"] == "true"
    assert response.headers["x-next-offset"] == "500"

    next_page = client.get(f"{API}/users", params={"offset": 500})

    assert next_page.status_code == 200, next_page.text
    assert len(next_page.json()) == 2


def test_user_directory_includes_deactivated_accounts_and_supports_search(client, session):
    admin = _make_user(session, "directory.search.admin")
    _assign(session, admin, Role.NATIONAL_ADMIN)
    target = _make_user(session, "directory.inactive.target", email="inactive@example.test")
    target.is_active = False
    session.add(target)
    session.commit()
    _login(client, session, admin.username)

    response = client.get(f"{API}/users/directory?search=inactive@example.test")

    assert response.status_code == 200, response.text
    assert response.json() == [
        {
            "id": target.id,
            "name": target.username,
            "username": target.username,
            "email": target.email,
            "is_active": False,
            "can_manage_password": True,
            "can_manage_status": True,
        }
    ]


def test_user_status_change_deactivates_sessions_and_blocks_self_deactivation(client, session):
    admin = _make_user(session, "status.admin")
    _assign(session, admin, Role.NATIONAL_ADMIN)
    target = _make_user(session, "status.target")
    csrf = _login(client, session, admin.username)

    response = client.patch(
        f"{API}/users/{target.id}/status",
        headers={"x-csrf-token": csrf},
        json={"is_active": False, "reason": "Account access ended."},
    )

    assert response.status_code == 200, response.text
    session.refresh(target)
    assert target.is_active is False
    assert target.updated_by == admin.id
    assert target.updated_at is not None
    assert response.json()["is_active"] is False
    assert (
        session.exec(
            select(AuditLog).where(
                AuditLog.entity_id == target.id,
                AuditLog.action == "user.deactivate",
            )
        ).first()
        is not None
    )

    response = client.patch(
        f"{API}/users/{admin.id}/status",
        headers={"x-csrf-token": csrf},
        json={"is_active": False, "reason": "Self deactivation test."},
    )

    assert response.status_code == 403, response.text


def test_user_status_change_preserves_final_centre_password_admin(client, session):
    centre = _make_centre(session, "STATUS-CENTRE")
    admin = _make_user(session, "status.delete.admin")
    target = _make_user(session, "status.password.admin")
    delete_role = _make_custom_role(session, "STATUS_DELETE_ADMIN", centre.id, "user.delete")
    password_role = _make_custom_role(session, "STATUS_PASSWORD_ADMIN", centre.id, "user.write")
    session.add_all(
        [
            UserCentreRole(user_id=admin.id, role_id=delete_role.id, centre_id=centre.id),
            UserCentreRole(user_id=target.id, role_id=password_role.id, centre_id=centre.id),
        ]
    )
    session.commit()
    csrf = _login(client, session, admin.username)

    response = client.patch(
        f"{API}/users/{target.id}/status",
        headers={"x-csrf-token": csrf},
        json={"is_active": False, "reason": "Test centre administrator protection."},
    )

    assert response.status_code == 409, response.text
    session.refresh(target)
    assert target.is_active is True


def test_national_user_roles_exclude_future_and_expired_assignments(client, session):
    admin = _make_user(session, "temporal.viewer")
    _assign(session, admin, Role.NATIONAL_ADMIN)
    target = _make_user(session, "temporal.subject")
    role = session.exec(select(RoleModel).where(RoleModel.name == Role.VIEWER.value)).one()
    now = utc_now()
    session.add_all(
        [
            UserCentreRole(
                user_id=target.id,
                role_id=role.id,
                valid_from=now - timedelta(days=4),
                expires_at=now - timedelta(days=3),
            ),
            UserCentreRole(
                user_id=target.id,
                role_id=role.id,
                valid_from=now + timedelta(days=2),
                expires_at=now + timedelta(days=3),
            ),
            UserCentreRole(
                user_id=target.id,
                role_id=role.id,
                valid_from=now - timedelta(days=1),
                expires_at=now + timedelta(days=1),
            ),
        ]
    )
    session.commit()
    _login(client, session, admin.username)

    response = client.get(f"{API}/users/{target.id}/roles", params={"limit": 200, "offset": 0})

    assert response.status_code == 200, response.text
    assignments = response.json()["items"]
    assert len(assignments) == 1
    assert assignments[0]["role_name"] == Role.VIEWER.value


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
            "reason": "Provide short term cover.",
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
            "reason": "Continue planned cover.",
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
            "reason": "Test server controlled provenance.",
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
        json={
            "role_name": "VIEWER",
            "centre_id": centre.id,
            "reason": "Test denied coordinator assignment.",
        },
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
    _assign(session, target, Role.NATIONAL_VIEWER, centre_id=None)
    csrf = _login(client, session, cadmin.username)

    resp = client.post(
        f"{API}/users/{target.id}/roles",
        json={
            "role_name": "NATIONAL_ADMIN",
            "reason": "Test denied national assignment.",
        },
        headers={"x-csrf-token": csrf},
    )
    assert resp.status_code == 403

    resp = client.post(
        f"{API}/users/{target.id}/roles",
        json={
            "role_name": "VIEWER",
            "centre_id": centre_y.id,
            "reason": "Test denied other centre assignment.",
        },
        headers={"x-csrf-token": csrf},
    )
    assert resp.status_code == 403

    resp = client.post(
        f"{API}/users/{target.id}/roles",
        json={
            "role_name": "VIEWER",
            "centre_id": centre_x.id,
            "reason": "Provide centre viewer access.",
        },
        headers={"x-csrf-token": csrf},
    )
    assert resp.status_code == 403, resp.text


def test_role_assigner_user_picker_and_role_history_are_centre_scoped(client, session):
    centre_x = _make_centre(session, "PICK-X")
    centre_y = _make_centre(session, "PICK-Y")
    assigner = _make_user(session, "picker.admin")
    _assign(session, assigner, Role.CENTRE_ADMIN, centre_id=centre_x.id)
    target = _make_user(session, "picker.target")
    _assign(session, target, Role.VIEWER, centre_id=centre_x.id)
    _assign(session, target, Role.VIEWER, centre_id=centre_y.id)
    temporary = _make_user(session, "picker.temporary")
    viewer = session.exec(select(RoleModel).where(RoleModel.name == Role.VIEWER.value)).one()
    now = utc_now()
    session.add(
        UserCentreRole(
            user_id=temporary.id,
            role_id=viewer.id,
            centre_id=centre_x.id,
            valid_from=now - timedelta(hours=1),
            expires_at=now + timedelta(days=1),
        )
    )
    session.commit()
    csrf = _login(client, session, assigner.username)

    picker = client.get(f"{API}/users/role-assignees")
    assert picker.status_code == 200, picker.text
    assert {item["id"] for item in picker.json()} == {assigner.id, target.id, temporary.id}

    directory = client.get(f"{API}/users/directory")
    assert directory.status_code == 200, directory.text
    assert temporary.id in {item["id"] for item in directory.json()}

    legacy_history = client.get(f"{API}/users/{target.id}/roles")
    assert legacy_history.status_code == 200, legacy_history.text
    assert [item["centre_id"] for item in legacy_history.json()] == [centre_x.id]

    history = client.get(f"{API}/users/{target.id}/roles", params={"limit": 200, "offset": 0})
    assert history.status_code == 200, history.text
    assert [item["centre_id"] for item in history.json()["items"]] == [centre_x.id]

    response = client.post(
        f"{API}/users/{target.id}/roles",
        headers={"x-csrf-token": csrf},
        json={
            "role_name": "VIEWER",
            "centre_id": centre_y.id,
            "reason": "Test denied second centre assignment.",
        },
    )
    assert response.status_code == 403


def test_child_centre_scope_does_not_include_parent_identities(client, session):
    parent = _make_centre(session, "SCOPE-PARENT")
    child = _make_centre(session, "SCOPE-CHILD")
    child.hierarchy_role = CentreHierarchyRole.SATELLITE
    child.parent_centre_id = parent.id
    session.add(child)
    session.commit()
    assigner = _make_user(session, "scope.child.admin")
    _assign(session, assigner, Role.CENTRE_ADMIN, centre_id=child.id)
    child_user = _make_user(session, "scope.child.user")
    _assign(session, child_user, Role.VIEWER, centre_id=child.id)
    parent_user = _make_user(session, "scope.parent.user")
    _assign(session, parent_user, Role.VIEWER, centre_id=parent.id)
    _login(client, session, assigner.username)

    picker = client.get(f"{API}/users/role-assignees")
    directory = client.get(f"{API}/users/directory")

    assert picker.status_code == 200, picker.text
    assert directory.status_code == 200, directory.text
    assert {item["id"] for item in picker.json()} == {assigner.id, child_user.id}
    assert {item["id"] for item in directory.json()} == {assigner.id, child_user.id}


def test_mixed_scope_user_cannot_assign_national_role(client, session):
    centre = _make_centre(session, "MIX")
    assigner = _make_user(session, "mixed.assigner")
    _assign(session, assigner, Role.NATIONAL_VIEWER)
    _assign(session, assigner, Role.CENTRE_ADMIN, centre_id=centre.id)
    target = _make_user(session, "mixed.target")
    csrf = _login(client, session, assigner.username)

    response = client.post(
        f"{API}/users/{target.id}/roles",
        json={
            "role_name": "NATIONAL_VIEWER",
            "reason": "Test denied national viewer assignment.",
        },
        headers={"x-csrf-token": csrf},
    )
    assert response.status_code == 403
