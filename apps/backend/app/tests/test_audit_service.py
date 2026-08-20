"""Typed audit writer, registry and fail-closed coverage."""

from __future__ import annotations

import pytest
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.audit_contract import (
    AuditEvent,
    AuditEventClass,
    AuditSource,
    redact_reason,
    redact_value,
)
from app.services.audit_registry import (
    ACTION_CATALOG,
    AUDIT_MAX_FIELDS_PER_MUTATION,
    COVERAGE_REGISTRY,
    CoverageStatus,
    covered_action_codes,
    deferred_or_gap_sites,
    require_action,
)
from app.services.audit_service import record_event, record_field_changes, record_registered

pytestmark = pytest.mark.unit


def _add_actor(session: Session, actor_id: str) -> None:
    session.add(User(id=actor_id, username=actor_id))
    role = session.exec(select(RoleModel).where(RoleModel.name == "NATIONAL_ADMIN")).one()
    session.add(UserCentreRole(user_id=actor_id, role_id=role.id, centre_id=None))
    session.flush()


def _add_scoped_actor(session: Session, actor_id: str, centre_id: str) -> None:
    session.add(User(id=actor_id, username=actor_id))
    role = session.exec(select(RoleModel).where(RoleModel.name == "CENTRE_ADMIN")).one()
    session.add(UserCentreRole(user_id=actor_id, role_id=role.id, centre_id=centre_id))
    session.flush()


def test_nested_filter_scope_only_redacts_secret_values() -> None:
    value = redact_value(
        "filter_scope",
        {
            "centre_id": "centre-a",
            "search": "Alice 0400 123 456",
            "credential": {"secret": "totp-secret"},
            "limit": 100,
        },
    )

    assert value is not None
    assert "centre-a" in value
    assert "Alice 0400 123 456" in value
    assert "totp-secret" not in value


def test_typed_audit_event_redacts_and_bounds_values(session: Session) -> None:
    _add_actor(session, "admin-1")
    record_event(
        session,
        AuditEvent(
            entity_type="user",
            entity_id="user-1",
            action="user.credential_change",
            actor_id="admin-1",
            event_class=AuditEventClass.SECURITY_DECISION,
            source=AuditSource.API,
            schema_version=2,
            redaction_policy="security-v2",
            field="token",
            old_value="secret-token",
            new_value="new-secret-token",
            correlation_id="request-1",
            reason="role_update",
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
    assert row.reason == "role_update"
    assert row.action == "user.credential_change"


def test_record_event_requires_authenticated_actor(session: Session) -> None:
    with pytest.raises(ValueError, match="requires .*actor_id"):
        record_event(
            session,
            AuditEvent(
                entity_type="user",
                entity_id="user-1",
                action="user.credential_change",
                actor_id=None,
            ),
        )


def test_audit_redacts_qr_and_token_fields() -> None:
    assert redact_value("qr_code", "qr-secret") == "[REDACTED]"
    assert redact_value("previous_qr_code", "old-secret") == "[REDACTED]"
    assert redact_value("token_reference", "token-secret") == "[REDACTED]"
    assert redact_value("apiKey", "api-secret") == "[REDACTED]"
    assert redact_value("qr_status", "active") == "active"
    assert redact_value("display_name", "Alice") == "Alice"
    assert redact_value(None, "unclassified-value") == "unclassified-value"
    nested = redact_value("metadata", {"qr": "qr-secret", "qr_status": "active"})
    assert nested is not None
    assert "qr-secret" not in nested
    assert "active" in nested
    assert redact_value("qr_payload", "qr-secret") == "[REDACTED]"
    assert redact_reason("password=bad") == "[REDACTED]"
    assert redact_reason("qr-code=bad") == "[REDACTED]"
    assert redact_reason("qr-token=bad") == "[REDACTED]"
    assert redact_reason("requestBody=secret") == "[REDACTED]"
    assert redact_reason("credential=bad") == "[REDACTED]"
    assert redact_reason("payload=bad") == "[REDACTED]"
    assert redact_reason("token abc") == "[REDACTED]"
    assert redact_reason("qr payload abc") == "[REDACTED]"
    assert redact_reason("token rotated") == "token rotated"
    assert redact_reason("secretary note") == "secretary note"
    assert redact_reason("operator note with PII") == "operator note with PII"
    assert redact_reason("jane.smith") == "jane.smith"
    assert redact_reason("role_update") == "role_update"


def test_audit_event_requires_field_for_values() -> None:
    with pytest.raises(ValueError, match="field is required"):
        AuditEvent(
            entity_type="sangat",
            entity_id="sangat-1",
            action="sangat.update",
            actor_id="admin-1",
            new_value="ACTIVE",
        )


def test_audit_event_rejects_unknown_redaction_policy() -> None:
    with pytest.raises(ValueError, match="Unsupported redaction policy"):
        AuditEvent(
            entity_type="sangat",
            entity_id="sangat-1",
            action="sevadar.update",
            actor_id="admin-1",
            redaction_policy="unknown-v9",
        )


def test_audit_event_rejects_unregistered_action() -> None:
    with pytest.raises(ValueError, match="Unregistered audit action"):
        AuditEvent(
            entity_type="user",
            entity_id="user-1",
            action="not.a.real.action",
            actor_id="admin-1",
        )


def test_action_catalog_has_unique_codes_and_covers_sites() -> None:
    assert len(ACTION_CATALOG) == len(set(ACTION_CATALOG))
    covered = covered_action_codes()
    # Every covered site action must exist in the catalog.
    assert covered <= frozenset(ACTION_CATALOG)
    # Catalog codes used by live writers are present.
    for code in (
        "user.password_reset",
        "user.role_grant",
        "user.role_revoke",
        "sevadar.update",
        "qr_credential.issue",
        "mfa.enrol",
        "mfa.step_up",
        "seva_demand.create",
        "reports.allocation.export",
        "reports.allocation.export.denied",
        "reports.compliance.export",
        "tour.cycle_transition",
    ):
        assert code in ACTION_CATALOG
        assert require_action(code).mandatory is True
    gaps = deferred_or_gap_sites()
    assert gaps
    assert any(e.status is CoverageStatus.DEFERRED for e in gaps)
    # No open GAP rows remain after Plan 09b Package 2; deferred inventory only.
    assert not any(e.status is CoverageStatus.GAP for e in gaps)
    assert not any(e.site == "domain:documents_protected_reads" for e in gaps)
    assert any(
        e.site == "domain:documents_protected_reads" and e.status is CoverageStatus.COVERED
        for e in COVERAGE_REGISTRY
    )
    assert any(e.site == "domain:reference_seed_only" for e in gaps)
    for code in (
        "sangat.create",
        "sangat.update",
        "attendance.record",
        "waitlist.create",
        "rotation.cycle_create",
        "centre.create",
        "seva.create",
    ):
        assert code in ACTION_CATALOG
        assert code in covered


def test_record_registered_fills_catalog_metadata(session: Session) -> None:
    _add_actor(session, "user-1")
    record_registered(
        session,
        action="mfa.enrol",
        entity_type="mfa_factor",
        entity_id="factor-1",
        actor_id="user-1",
        field="totp",
        new_value="confirmed",
    )
    session.commit()
    row = session.exec(select(AuditLog)).one()
    assert row.action == "mfa.enrol"
    assert row.event_class == "SECURITY_DECISION"
    assert row.redaction_policy == "security-v2"
    assert row.source == "API"


def test_mutation_and_audit_commit_together(session: Session) -> None:
    _add_actor(session, "actor-1")
    centre = Centre(name="Audit Centre", code="AUD", state="VIC")
    session.add(centre)
    record_registered(
        session,
        action="sevadar.update",
        entity_type="sevadar",
        entity_id="sd-1",
        actor_id="actor-1",
        centre_id=centre.id,
        field="status",
        old_value="ACTIVE",
        new_value="INACTIVE",
    )
    session.commit()

    assert session.get(Centre, centre.id) is not None
    assert session.exec(select(AuditLog).where(AuditLog.action == "sevadar.update")).one()


def test_scoped_actor_can_write_descendant_centre_event(session: Session) -> None:
    parent = Centre(name="Parent Centre", code="PAR")
    session.add(parent)
    session.flush()
    child = Centre(name="Child Centre", code="CHI", parent_centre_id=parent.id)
    session.add(child)
    session.flush()
    _add_scoped_actor(session, "parent-actor", parent.id)

    record_registered(
        session,
        action="sevadar.update",
        entity_type="sevadar",
        entity_id="sd-child",
        actor_id="parent-actor",
        centre_id=child.id,
        field="status",
        new_value="ACTIVE",
    )


def test_scoped_actor_cannot_write_ancestor_centre_event(session: Session) -> None:
    parent = Centre(name="Parent Centre", code="PAR")
    session.add(parent)
    session.flush()
    child = Centre(name="Child Centre", code="CHI", parent_centre_id=parent.id)
    session.add(child)
    session.flush()
    _add_scoped_actor(session, "child-actor", child.id)

    with pytest.raises(ValueError, match="outside the requested centre"):
        record_registered(
            session,
            action="sevadar.update",
            entity_type="sevadar",
            entity_id="sd-parent",
            actor_id="child-actor",
            centre_id=parent.id,
            field="status",
            new_value="ACTIVE",
        )


def test_scoped_actor_centre_cycle_terminates(session: Session) -> None:
    first = Centre(name="Cycle One", code="C1")
    second = Centre(name="Cycle Two", code="C2")
    unrelated = Centre(name="Unrelated", code="C3")
    session.add_all([first, second, unrelated])
    session.flush()
    first.parent_centre_id = second.id
    second.parent_centre_id = first.id
    session.flush()
    _add_scoped_actor(session, "cycle-actor", unrelated.id)

    with pytest.raises(ValueError, match="outside the requested centre"):
        record_registered(
            session,
            action="sevadar.update",
            entity_type="sevadar",
            entity_id="sd-cycle",
            actor_id="cycle-actor",
            centre_id=first.id,
            field="status",
            new_value="ACTIVE",
        )


def test_national_flag_grants_cross_centre_audit_scope(session: Session) -> None:
    centre = Centre(name="National Scope", code="NAS")
    session.add(centre)
    actor = User(id="flag-national", username="flag-national")
    role = RoleModel(name="CUSTOM_NATIONAL", is_national=True)
    session.add_all([actor, role])
    session.flush()
    session.add(UserCentreRole(user_id=actor.id, role_id=role.id, centre_id=None))
    session.flush()

    record_registered(
        session,
        action="sevadar.update",
        entity_type="sevadar",
        entity_id="sd-national",
        actor_id=actor.id,
        centre_id=centre.id,
        field="status",
        new_value="ACTIVE",
    )


def test_writer_failure_rolls_back_mutation(session: Session) -> None:
    centre = Centre(name="Rollback Centre", code="RBC", state="NSW")
    session.add(centre)
    session.flush()
    centre_id = centre.id

    with pytest.raises(ValueError, match="Unregistered audit action"):
        record_registered(
            session,
            action="not.registered",
            entity_type="sevadar",
            entity_id="sd-2",
            actor_id="actor-1",
            centre_id=centre_id,
            field="status",
            new_value="INACTIVE",
        )
    session.rollback()

    assert session.get(Centre, centre_id) is None
    assert session.exec(select(AuditLog)).all() == []


def test_security_policy_redacts_password_field(session: Session) -> None:
    _add_actor(session, "admin-1")
    record_registered(
        session,
        action="user.password_reset",
        entity_type="user",
        entity_id="user-9",
        actor_id="admin-1",
        field="password",
        old_value="plaintext-should-never-persist",
        new_value="also-secret",
    )
    session.commit()
    row = session.exec(select(AuditLog)).one()
    assert row.redaction_policy == "security-v2"
    assert row.old_value == "[REDACTED]"
    assert row.new_value == "[REDACTED]"
    assert row.event_class == "SECURITY_DECISION"


def test_field_changes_require_registered_action_and_bound(session: Session) -> None:
    _add_actor(session, "actor-1")
    record_field_changes(
        session,
        entity_type="sevadar",
        entity_id="sd-3",
        actor_id="actor-1",
        centre_id=None,
        before={"a": 1, "b": 2},
        after={"a": 9, "b": 2},
        action="sevadar.update",
    )
    session.commit()
    rows = session.exec(select(AuditLog)).all()
    assert len(rows) == 1
    assert rows[0].field == "a"
    assert rows[0].action == "sevadar.update"

    too_many_before = {f"f{i}": i for i in range(AUDIT_MAX_FIELDS_PER_MUTATION + 1)}
    too_many_after = {f"f{i}": i + 1 for i in range(AUDIT_MAX_FIELDS_PER_MUTATION + 1)}
    with pytest.raises(ValueError, match="Too many field changes"):
        record_field_changes(
            session,
            entity_type="sevadar",
            entity_id="sd-4",
            actor_id="actor-1",
            centre_id=None,
            before=too_many_before,
            after=too_many_after,
            action="sevadar.update",
        )


def test_mandatory_actions_are_marked() -> None:
    for code in (
        "user.password_reset",
        "user.role_grant",
        "user.role_revoke",
        "mfa.enrol",
        "reports.allocation.export.denied",
    ):
        assert require_action(code).mandatory is True
