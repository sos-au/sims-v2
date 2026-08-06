"""Typed audit event contract and bounded redaction rules."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Any


class AuditEventClass(str, Enum):
    DOMAIN_CHANGE = "DOMAIN_CHANGE"
    CONFIG = "CONFIG"
    SECURITY_DECISION = "SECURITY_DECISION"
    ACCESS_ACTIVITY = "ACCESS_ACTIVITY"
    SYSTEM_IMPORT = "SYSTEM_IMPORT"


class AuditSource(str, Enum):
    UNKNOWN = "UNKNOWN"
    API = "API"
    IMPORT = "IMPORT"
    SYSTEM = "SYSTEM"
    MIGRATION = "MIGRATION"
    SUPPORT = "SUPPORT"


_REDACTED_FIELDS = frozenset(
    {
        "password",
        "password_hash",
        "token",
        "token_digest",
        "csrf_token",
        "access_token",
        "secret",
        "raw_payload",
        "api_key",
        "api_secret",
        "session_id",
        "request_body",
        "raw_document",
        "file_content",
        "private_key",
        "qr_code",
        "previous_qr_code",
    }
)
_REDACTION_POLICIES = frozenset({"default-v1", "security-v2"})
_ALLOWED_REASON_CODES = frozenset(
    {
        "accepted",
        "audit_evidence_export",
        "bootstrap",
        "card_retired",
        "check_in_failed",
        "check_in_rejected",
        "call",
        "compromised",
        "default_role",
        "expired",
        "fixture_reset",
        "invalid_centre",
        "in_person",
        "manual_revoke",
        "migration",
        "migrated_previous",
        "email",
        "replaced",
        "rejected",
        "reports.allocation.export",
        "restored_previous",
        "role_update",
        "sms",
        "sangat_off_waitlist",
        "sangat_on_waitlist",
        "sangat_on_waitlist_revive",
        "totp_assurance",
    }
)


@dataclass(frozen=True)
class AuditEvent:
    entity_type: str
    entity_id: str
    action: str
    actor_id: str | None
    event_class: AuditEventClass = AuditEventClass.DOMAIN_CHANGE
    source: AuditSource = AuditSource.API
    schema_version: int = 1
    centre_id: str | None = None
    field: str | None = None
    old_value: Any = None
    new_value: Any = None
    correlation_id: str | None = None
    reason: str | None = None
    subject_version: int | None = None
    redaction_policy: str = "default-v1"

    def __post_init__(self) -> None:
        if self.schema_version < 1:
            raise ValueError("schema_version must be positive")
        if self.redaction_policy not in _REDACTION_POLICIES:
            raise ValueError("Unsupported redaction policy")
        # Lazy import avoids circular dependency with audit_registry.
        from app.services.audit_registry import require_action

        require_action(self.action)


def _normalise_name(value: str | None) -> str:
    acronym_case = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", value or "")
    camel_case = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", acronym_case)
    return re.sub(r"[^a-z0-9]+", "_", camel_case.lower()).strip("_")


def redact_value(field: str | None, value: Any) -> str | None:
    if value is None:
        return None
    normalised_field = _normalise_name(field)
    if not normalised_field:
        return "[REDACTED]"
    if (
        normalised_field in _REDACTED_FIELDS
        or "token" in normalised_field
        or "password" in normalised_field
        or "secret" in normalised_field
        or "credential" in normalised_field
        or "payload" in normalised_field
        or "qr" in normalised_field
        or "raw_" in normalised_field
    ):
        return "[REDACTED]"
    if isinstance(value, (dict, list, tuple)):
        return str(_redact_structure(value))[:500]
    return str(value)[:500]


def _redact_structure(value: Any) -> Any:
    if isinstance(value, dict):
        redacted: dict[str, Any] = {}
        for key, item in value.items():
            normalised_key = _normalise_name(str(key))
            if (
                normalised_key in _REDACTED_FIELDS
                or normalised_key in {"q", "search", "phone", "mobile", "email", "name"}
                or any(
                    part in normalised_key
                    for part in ("token", "password", "secret", "credential", "qr", "raw_")
                )
            ):
                redacted[str(key)] = "[REDACTED]"
            else:
                redacted[str(key)] = _redact_structure(item)
        return redacted
    if isinstance(value, (list, tuple)):
        return [_redact_structure(item) for item in value]
    return value


def redact_reason(reason: str | None) -> str | None:
    if reason is None:
        return None
    value = reason.strip().lower()
    return value if value in _ALLOWED_REASON_CODES else "[REDACTED]"
