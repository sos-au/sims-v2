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
        "id_qr_code",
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
        "credential",
        "credential_value",
        "credential_secret",
        "credential_hash",
        "qr_code",
        "previous_qr_code",
        "qr_token",
        "qr",
        "payload",
    }
)
_REDACTION_POLICIES = frozenset({"default-v1", "security-v2"})
_SENSITIVE_REASON_RE = re.compile(
    r"(?:\b(?:password|token|secret|credential|payload|csrf)\b\s*[:=]|"
    r"\b(?:password|token|secret|credential|payload)\b\s+(?!(?:"
    r"rotated|issued|replaced|restored|revoked|expired|accepted|rejected|"
    r"resolved|generated|created|updated)\b)\S+|"
    r"\b(?:request[_ -]?body|requestbody|raw[_ -]?(?:document|payload))\s*[:=]|"
    r"\b(?:api[_ -]?key|private[_ -]?key)\b\s*[:=]|"
    r"\bbearer\s+\S+|"
    r"\bqr(?:[_ -](?:code|token|secret|credential|payload))?\s*[:=])",
    re.IGNORECASE,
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
        if (self.old_value is not None or self.new_value is not None) and not _normalise_name(
            self.field
        ):
            raise ValueError("field is required when audit values are present")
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
    if _is_sensitive_field(normalised_field):
        return "[REDACTED]"
    if isinstance(value, (dict, list, tuple)):
        return str(_redact_structure(value))[:500]
    return str(value)[:500]


def _is_sensitive_field(normalised_field: str) -> bool:
    if not normalised_field:
        return False
    if normalised_field in _REDACTED_FIELDS:
        return True
    if normalised_field.startswith("raw_"):
        return True
    parts = set(normalised_field.split("_"))
    if "payload" in parts and not parts & {"hash", "digest"}:
        return True
    return bool(parts & {"password", "token", "secret"})


def _redact_structure(value: Any) -> Any:
    if isinstance(value, dict):
        redacted: dict[str, Any] = {}
        for key, item in value.items():
            normalised_key = _normalise_name(str(key))
            if _is_sensitive_field(normalised_key):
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
    value = reason.strip()
    if not value:
        return None
    if _SENSITIVE_REASON_RE.search(value):
        return "[REDACTED]"
    return value[:500]
