"""Typed audit writer coverage."""

from __future__ import annotations

import pytest
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.services.audit_contract import (
    AuditEvent,
    AuditEventClass,
    AuditSource,
    redact_reason,
    redact_value,
)
from app.services.audit_service import record_event

pytestmark = pytest.mark.unit


def test_typed_audit_event_redacts_and_bounds_values(session: Session) -> None:
    record_event(
        session,
        AuditEvent(
            entity_type="user",
            entity_id="user-1",
            action="credential.change",
            actor_id="admin-1",
            event_class=AuditEventClass.SECURITY_DECISION,
            source=AuditSource.API,
            schema_version=2,
            redaction_policy="security-v2",
            field="token",
            old_value="secret-token",
            new_value="new-secret-token",
            correlation_id="request-1",
            reason="role update",
            subject_version=4,
        ),
    )
    session.commit()

    row = session.exec(select(AuditLog)).one()
    assert row.event_class == "SECURITY_DECISION"
    assert row.source == "API"
    assert row.schema_version == 2
    assert row.old_value == "[REDACTED]"
    assert row.new_value == "[REDACTED]"
    assert row.correlation_id == "request-1"
    assert row.subject_version == 4
    assert row.redaction_policy == "security-v2"
    assert row.reason == "role update"


def test_audit_redacts_qr_and_token_fields() -> None:
    assert redact_value("qr_code", "qr-secret") == "[REDACTED]"
    assert redact_value("previous_qr_code", "old-secret") == "[REDACTED]"
    assert redact_value("token_reference", "token-secret") == "[REDACTED]"
    assert redact_value("apiKey", "api-secret") == "[REDACTED]"
    assert redact_value(None, "unclassified-secret") == "[REDACTED]"
    assert redact_value(" ", "unclassified-secret") == "[REDACTED]"
    assert redact_reason("password=bad") == "[REDACTED]"
    assert redact_reason("qr-code=bad") == "[REDACTED]"
    assert redact_reason("requestBody=secret") == "[REDACTED]"


def test_audit_event_rejects_unknown_redaction_policy() -> None:
    with pytest.raises(ValueError, match="Unsupported redaction policy"):
        AuditEvent(
            entity_type="member",
            entity_id="member-1",
            action="update",
            actor_id="admin-1",
            redaction_policy="unknown-v9",
        )
