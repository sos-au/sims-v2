"""Privileged-action TOTP assurance gates (Plan 16 Package 1).

RBAC stays in ``get_effective_access`` / ``require_permission``. This module
only adds the Decision 001 step-up requirement for the privileged matrix.
"""

from __future__ import annotations

from app.models.user import AuthSession
from app.services.mfa_totp import has_totp_assurance

# Temporary policy switch pending stakeholder approval of privileged-action MFA.
TOTP_ENFORCEMENT_ENABLED = False

# Permissions that require TOTP session assurance after RBAC allows the call.
PRIVILEGED_PERMISSIONS: frozenset[str] = frozenset(
    {
        "user.write",
        "user.delete",
        "role.assign",
        "role.manage",
        "reports.allocation.export",
        "reports.compliance.export",
        "reports.attendance.export",
        "reports.seva.export",
        "reports.custom_report.export",
        "sevadar.export",
        "sevadar.profile.export",
        "seva.export",
        "sangat.export",
        "family.export",
        "waitlist.export",
        "attendance.export",
        "rotation.export",
        "phone_tree.export",
        "phone_tree.import",
        "sangat_attendance.export",
        "qr_credential.reset",
    }
)


def permission_requires_totp(permission: str) -> bool:
    return TOTP_ENFORCEMENT_ENABLED and permission in PRIVILEGED_PERMISSIONS


def any_permission_requires_totp(permissions: frozenset[str] | set[str]) -> bool:
    return TOTP_ENFORCEMENT_ENABLED and bool(PRIVILEGED_PERMISSIONS & frozenset(permissions))


def assert_totp_assurance(session: AuthSession) -> None:
    if not has_totp_assurance(session):
        raise PermissionError("Requires TOTP step-up")


def is_elevated(session: AuthSession) -> bool:
    return has_totp_assurance(session)
