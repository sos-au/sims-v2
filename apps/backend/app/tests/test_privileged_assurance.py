"""Plan 16 Package 1 — privileged permission matrix helpers."""

from __future__ import annotations

import pytest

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
    assert permission_requires_totp("qr_credential.write")
    assert not permission_requires_totp("sangat.read")
    assert any_permission_requires_totp(frozenset({"user.write", "sangat.read"}))
    assert "user.delete" in PRIVILEGED_PERMISSIONS
