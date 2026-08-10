"""Plan 16 Package 1 — privileged permission matrix helpers."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.api.deps import allowed_centre_ids_for_permission, require_totp_assurance
from app.core.time import utc_now
from app.models.user import AuthSession
from app.services import privileged_assurance
from app.services.auth import EffectiveAccess
from app.services.mfa_totp import generate_secret, totp_code
from app.services.privileged_assurance import (
    PRIVILEGED_PERMISSIONS,
    any_permission_requires_totp,
    permission_requires_totp,
)

pytestmark = pytest.mark.unit


def test_privileged_totp_policy_defaults_to_paused() -> None:
    assert privileged_assurance.TOTP_ENFORCEMENT_ENABLED is False
    assert not permission_requires_totp("user.write")
    assert not any_permission_requires_totp(PRIVILEGED_PERMISSIONS)


def test_totp_code_stable_for_counter():
    secret = generate_secret()
    assert totp_code(secret, counter=1) == totp_code(secret, counter=1)
    assert totp_code(secret, counter=1) != totp_code(secret, counter=2)


def test_privileged_matrix_covers_user_role_and_export(monkeypatch):
    monkeypatch.setattr(privileged_assurance, "TOTP_ENFORCEMENT_ENABLED", False)
    expected = {
        "user.write",
        "role.assign",
        "reports.allocation.export",
        "reports.compliance.export",
        "reports.attendance.export",
        "reports.seva.export",
        "sevadar.export",
        "sevadar.profile.export",
        "sangat.export",
        "family.export",
        "waitlist.export",
        "seva.export",
        "id_cards.export",
        "attendance.export",
        "rotation.export",
        "sangat_attendance.export",
        "qr_credential.write",
    }
    assert expected <= PRIVILEGED_PERMISSIONS
    assert not any_permission_requires_totp(PRIVILEGED_PERMISSIONS)
    assert not permission_requires_totp("user.write")
    assert not permission_requires_totp("sangat.read")
    assert not any_permission_requires_totp(frozenset({"user.write", "sangat.read"}))
    assert "user.delete" in PRIVILEGED_PERMISSIONS


def test_privileged_matrix_can_be_reenabled(monkeypatch):
    monkeypatch.setattr(privileged_assurance, "TOTP_ENFORCEMENT_ENABLED", True)

    assert permission_requires_totp("user.write")
    assert any_permission_requires_totp(frozenset({"user.write", "sangat.read"}))


def test_export_permission_scope_does_not_follow_unrelated_centre_access():
    access = EffectiveAccess(
        national_permissions=frozenset(),
        centre_permissions={
            "centre-a": frozenset({"attendance.export"}),
            "centre-b": frozenset({"attendance.read"}),
        },
        role_names=(),
        is_national=False,
    )

    assert allowed_centre_ids_for_permission(access, "attendance.export") == ["centre-a"]
    with pytest.raises(HTTPException):
        allowed_centre_ids_for_permission(access, "attendance.export", "centre-b")


def test_shared_totp_guard_runs_denial_callback_before_403(monkeypatch):
    monkeypatch.setattr(privileged_assurance, "TOTP_ENFORCEMENT_ENABLED", True)
    now = utc_now()
    auth_session = AuthSession(
        user_id="user-id",
        token_digest="token-digest",
        csrf_token="csrf-token",
        user_security_version=1,
        idle_expires_at=now,
        expires_at=now,
    )
    denied: list[bool] = []

    with pytest.raises(HTTPException) as exc_info:
        require_totp_assurance(
            auth_session,
            permission="reports.allocation.export",
            on_denied=lambda: denied.append(True),
        )

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == "Requires TOTP step-up"
    assert denied == [True]


def test_shared_totp_guard_follows_central_permission_matrix():
    now = utc_now()
    auth_session = AuthSession(
        user_id="user-id",
        token_digest="token-digest",
        csrf_token="csrf-token",
        user_security_version=1,
        idle_expires_at=now,
        expires_at=now,
    )

    require_totp_assurance(auth_session, permission="sangat.read")
