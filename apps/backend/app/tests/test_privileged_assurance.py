"""Plan 16 Package 1 — privileged permission matrix helpers."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.api.deps import allowed_centre_ids_for_permission
from app.services.auth import EffectiveAccess
from app.services.mfa_totp import generate_secret, totp_code
from app.services.privileged_assurance import (
    PRIVILEGED_PERMISSIONS,
    any_permission_requires_totp,
    permission_requires_totp,
)

pytestmark = pytest.mark.unit


def test_totp_code_stable_for_counter():
    secret = generate_secret()
    assert totp_code(secret, counter=1) == totp_code(secret, counter=1)
    assert totp_code(secret, counter=1) != totp_code(secret, counter=2)


def test_privileged_matrix_covers_user_role_and_export():
    assert permission_requires_totp("user.write")
    assert permission_requires_totp("role.assign")
    assert permission_requires_totp("reports.allocation.export")
    assert permission_requires_totp("reports.compliance.export")
    assert permission_requires_totp("reports.attendance.export")
    assert permission_requires_totp("reports.seva.export")
    assert permission_requires_totp("sevadar.export")
    assert permission_requires_totp("sevadar.profile.export")
    assert permission_requires_totp("sangat.export")
    assert permission_requires_totp("family.export")
    assert permission_requires_totp("waitlist.export")
    assert permission_requires_totp("seva.export")
    assert permission_requires_totp("id_cards.export")
    assert permission_requires_totp("attendance.export")
    assert permission_requires_totp("rotation.export")
    assert permission_requires_totp("sangat_attendance.export")
    assert permission_requires_totp("qr_credential.write")
    assert not permission_requires_totp("sangat.read")
    assert any_permission_requires_totp(frozenset({"user.write", "sangat.read"}))
    assert "user.delete" in PRIVILEGED_PERMISSIONS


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
