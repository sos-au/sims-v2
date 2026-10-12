"""Catalogue and custom-role management endpoints."""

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


def _make_user(session: Session, username: str) -> User:
    user = User(username=username)
    session.add(user)
    session.flush()
    ensure_local_credential(session, user, PASSWORD)
    session.commit()
    session.refresh(user)
    return user


def _assign(session: Session, user: User, role: Role, centre_id: str | None = None) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def _login_elevated(client, session: Session, username: str) -> str:
    response = client.post(f"{API}/auth/login", json={"username": username, "password": PASSWORD})
    assert response.status_code == 200, response.text
    from app.models.user import AuthSession
    from app.services.local_auth import SESSION_COOKIE_NAME, token_digest
    from app.services.mfa_totp import ASSURANCE_TOTP

    token = client.cookies.get(SESSION_COOKIE_NAME)
    assert token
    auth_session = session.exec(
        select(AuthSession).where(AuthSession.token_digest == token_digest(token))
    ).one()
    auth_session.assurance_level = ASSURANCE_TOTP
    auth_session.assurance_expires_at = utc_now() + timedelta(hours=1)
    session.add(auth_session)
    session.commit()
    return response.json()["csrf_token"]


def test_national_admin_can_catalogue_create_update_clone_and_archive_role(
    migrated_client, migrated_session
):
    centre = Centre(name="Role Admin Centre", code="ROLE-ADMIN")
    migrated_session.add(centre)
    migrated_session.commit()
    admin = _make_user(migrated_session, "role.catalogue.admin")
    _assign(migrated_session, admin, Role.NATIONAL_ADMIN)
    csrf = _login_elevated(migrated_client, migrated_session, admin.username)

    catalogue = migrated_client.get(f"{API}/roles/catalogue")
    assert catalogue.status_code == 200, catalogue.text
    data = catalogue.json()
    assert data["can_manage"] is True
    assert {role["label"] for role in data["roles"]} >= {
        "National administrator",
        "Centre administrator",
    }
    assert any(permission["code"] == "role.manage" for permission in data["permissions"])

    created = migrated_client.post(
        f"{API}/roles",
        headers={"x-csrf-token": csrf},
        json={
            "label": "Event steward",
            "description": "Read event schedules for local planning.",
            "permission_codes": ["event.read"],
            "reason": "Create a clear local planning role.",
            "owner_centre_id": centre.id,
        },
    )
    assert created.status_code == 201, created.text
    role = created.json()
    assert role["is_system"] is False
    assert role["permission_codes"] == ["event.read"]

    scheduled_user = _make_user(migrated_session, "scheduled.role.user")
    role_row = migrated_session.get(RoleModel, role["id"])
    assert role_row is not None
    scheduled_from = utc_now() + timedelta(days=2)
    scheduled_assignment = UserCentreRole(
        user_id=scheduled_user.id,
        role_id=role_row.id,
        centre_id=centre.id,
        valid_from=scheduled_from,
        expires_at=scheduled_from + timedelta(days=2),
    )
    migrated_session.add(scheduled_assignment)
    migrated_session.commit()
    scheduled_catalogue = migrated_client.get(f"{API}/roles/catalogue")
    assert scheduled_catalogue.status_code == 200, scheduled_catalogue.text
    scheduled_view = next(
        item for item in scheduled_catalogue.json()["roles"] if item["id"] == role["id"]
    )
    assert scheduled_view["assigned_user_count"] == 0
    assert scheduled_view["scheduled_user_count"] == 1
    migrated_session.delete(scheduled_assignment)
    migrated_session.commit()

    updated = migrated_client.patch(
        f"{API}/roles/{role['id']}",
        headers={"x-csrf-token": csrf},
        json={
            "version": role["version"],
            "label": "Event planning steward",
            "description": "Read and maintain local event schedules.",
            "permission_codes": ["event.read", "event.write"],
            "reason": "The steward also maintains schedules.",
        },
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["version"] == role["version"] + 1
    assert updated.json()["permission_codes"] == ["event.read", "event.write"]

    cloned = migrated_client.post(
        f"{API}/roles/{role['id']}/clone",
        headers={"x-csrf-token": csrf},
        json={
            "label": "Event planning backup",
            "description": "Backup access for event planning.",
            "permission_codes": ["event.read", "event.write"],
            "reason": "Provide backup coverage.",
            "owner_centre_id": centre.id,
        },
    )
    assert cloned.status_code == 201, cloned.text
    assert cloned.json()["permission_codes"] == ["event.read", "event.write"]

    archived = migrated_client.post(
        f"{API}/roles/{role['id']}/archive",
        headers={"x-csrf-token": csrf},
        json={"reason": "Role is no longer needed.", "version": updated.json()["version"]},
    )
    assert archived.status_code == 200, archived.text
    assert archived.json()["is_active"] is False


def test_oversized_role_snapshot_falls_back_to_digest_encoding(migrated_client, migrated_session):
    admin = _make_user(migrated_session, "large.role.snapshot.admin")
    _assign(migrated_session, admin, Role.NATIONAL_ADMIN)
    csrf = _login_elevated(migrated_client, migrated_session, admin.username)
    catalogue = migrated_client.get(f"{API}/roles/catalogue")
    assert catalogue.status_code == 200, catalogue.text
    permission_codes = sorted(
        {permission["code"] for permission in catalogue.json()["permissions"]}
    )[:100]
    assert sum(map(len, permission_codes)) > 300

    response = migrated_client.post(
        f"{API}/roles",
        headers={"x-csrf-token": csrf},
        json={
            "label": "Large national audit snapshot role",
            "description": "Exercise a role snapshot that exceeds its audit value limit.",
            "is_national": True,
            "permission_codes": permission_codes,
            "reason": "Keep long role snapshots valid in the audit log.",
        },
    )
    assert response.status_code == 201, response.text
    role_id = response.json()["id"]
    audits = migrated_session.exec(
        select(AuditLog).where(
            AuditLog.entity_id == role_id,
            AuditLog.action == "role.create",
        )
    ).all()
    assert audits
    snapshot = audits[0].new_value or ""
    assert len(snapshot) <= 500
    assert (
        "sha256-codes" in snapshot
        or "zlib+base64-json" in snapshot
        or "permission_codes" in snapshot
    )


def test_centre_admin_cannot_create_national_custom_role(migrated_client, migrated_session):
    centre = Centre(name="Role Centre", code="ROLE-CENTRE")
    migrated_session.add(centre)
    migrated_session.commit()
    centre_admin = _make_user(migrated_session, "role.centre.admin")
    _assign(migrated_session, centre_admin, Role.CENTRE_ADMIN, centre_id=centre.id)
    csrf = _login_elevated(migrated_client, migrated_session, centre_admin.username)

    response = migrated_client.post(
        f"{API}/roles",
        headers={"x-csrf-token": csrf},
        json={
            "label": "National custom role",
            "description": "This must not be allowed.",
            "is_national": True,
            "permission_codes": ["event.read"],
            "reason": "Test denied national scope.",
        },
    )
    assert response.status_code == 403


def test_centre_role_accepts_centre_scoped_permission(migrated_client, migrated_session):
    centre = Centre(name="Scoped Role Centre", code="SCOPED-ROLE")
    migrated_session.add(centre)
    migrated_session.commit()
    admin = _make_user(migrated_session, "scoped.role.admin")
    _assign(migrated_session, admin, Role.NATIONAL_ADMIN)
    csrf = _login_elevated(migrated_client, migrated_session, admin.username)

    response = migrated_client.post(
        f"{API}/roles",
        headers={"x-csrf-token": csrf},
        json={
            "label": "Scoped taxonomy manager",
            "description": "This remains centre scoped.",
            "permission_codes": ["seva_area.manage"],
            "reason": "Verify centre-scoped permission boundary.",
            "owner_centre_id": centre.id,
        },
    )

    assert response.status_code == 201, response.text


def test_mixed_scope_user_needs_national_management_permission(migrated_client, migrated_session):
    centre = Centre(name="Mixed Role Centre", code="MIXED-ROLE")
    migrated_session.add(centre)
    migrated_session.commit()
    user = _make_user(migrated_session, "mixed.role.manager")
    _assign(migrated_session, user, Role.NATIONAL_VIEWER)
    _assign(migrated_session, user, Role.CENTRE_ADMIN, centre_id=centre.id)
    csrf = _login_elevated(migrated_client, migrated_session, user.username)

    response = migrated_client.post(
        f"{API}/roles",
        headers={"x-csrf-token": csrf},
        json={
            "label": "Blocked national role",
            "description": "This must stay outside centre scope.",
            "is_national": True,
            "permission_codes": ["event.read"],
            "reason": "Test exact national management scope.",
        },
    )
    assert response.status_code == 403
