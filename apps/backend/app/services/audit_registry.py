"""Stable audit action catalog and route/service coverage registry.

Package 0 contract: every material write (and known deferred gap) is listed
here before Package 1 callers record events. Retention class is contract
metadata only in this slice — not a new ``audit_log`` column.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from app.services.audit_contract import AuditEventClass, AuditSource

# ---------------------------------------------------------------------------
# Bounds (aligned with AuditLog column limits and GET /audit-log)
# ---------------------------------------------------------------------------

AUDIT_VALUE_MAX_LEN = 500
AUDIT_REASON_MAX_LEN = 500
AUDIT_ACTION_MAX_LEN = 40
AUDIT_MAX_FIELDS_PER_MUTATION = 50
AUDIT_LIST_DEFAULT_LIMIT = 100
AUDIT_LIST_MAX_LIMIT = 500
AUDIT_LIST_MAX_OFFSET = 100_000


class AuditRetentionClass(str, Enum):
    OPERATIONAL_V1 = "operational-v1"
    SECURITY_V1 = "security-v1"
    LEGACY_UNKNOWN_V1 = "legacy-unknown-v1"


class AuditActorRule(str, Enum):
    AUTHENTICATED_PRINCIPAL = "authenticated_principal"
    SYSTEM = "system"
    LEGACY_UNKNOWN = "legacy_unknown"


class CoverageStatus(str, Enum):
    COVERED = "COVERED"
    GAP = "GAP"
    DEFERRED = "DEFERRED"


@dataclass(frozen=True)
class AuditActionSpec:
    code: str
    event_class: AuditEventClass
    default_source: AuditSource
    redaction_policy: str
    retention_class: AuditRetentionClass
    actor_rule: AuditActorRule
    mandatory: bool
    description: str


@dataclass(frozen=True)
class CoverageEntry:
    """Maps a known write site or deferred domain to coverage status."""

    site: str
    status: CoverageStatus
    action_codes: tuple[str, ...]
    note: str = ""


def _action(
    code: str,
    *,
    event_class: AuditEventClass,
    redaction_policy: str = "default-v1",
    retention_class: AuditRetentionClass = AuditRetentionClass.OPERATIONAL_V1,
    actor_rule: AuditActorRule = AuditActorRule.AUTHENTICATED_PRINCIPAL,
    default_source: AuditSource = AuditSource.API,
    mandatory: bool = True,
    description: str,
) -> AuditActionSpec:
    if len(code) > AUDIT_ACTION_MAX_LEN:
        raise ValueError(f"action code exceeds {AUDIT_ACTION_MAX_LEN}: {code}")
    return AuditActionSpec(
        code=code,
        event_class=event_class,
        default_source=default_source,
        redaction_policy=redaction_policy,
        retention_class=retention_class,
        actor_rule=actor_rule,
        mandatory=mandatory,
        description=description,
    )


ACTION_CATALOG: dict[str, AuditActionSpec] = {
    spec.code: spec
    for spec in (
        _action(
            "user.password_reset",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Admin reset of a local credential",
        ),
        _action(
            "user.create",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Create a local user principal",
        ),
        _action(
            "user.create.system",
            event_class=AuditEventClass.SYSTEM_IMPORT,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            actor_rule=AuditActorRule.SYSTEM,
            default_source=AuditSource.SYSTEM,
            description="Create a local user principal by trusted provisioning",
        ),
        _action(
            "user.role_grant",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Grant a role assignment to a user",
        ),
        _action(
            "user.role_grant.system",
            event_class=AuditEventClass.SYSTEM_IMPORT,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            actor_rule=AuditActorRule.SYSTEM,
            default_source=AuditSource.SYSTEM,
            description="Grant a role by trusted provisioning",
        ),
        _action(
            "user.role_revoke",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Revoke a role assignment from a user",
        ),
        _action(
            "user.credential_change",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Generic credential/token evidence (tests and security paths)",
        ),
        _action(
            "sevadar.update",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Sevadar profile field updates",
        ),
        _action(
            "qr_credential.issue",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Issue opaque QR credential",
        ),
        _action(
            "qr_credential.restore",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Restore previous QR credential",
        ),
        _action(
            "qr_credential.revoke",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Revoke QR credential",
        ),
        _action(
            "qr_credential.expire",
            event_class=AuditEventClass.SYSTEM_IMPORT,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            default_source=AuditSource.SYSTEM,
            description="Expire QR credential",
        ),
        _action(
            "qr_credential.resolve",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Accepted QR token resolution",
        ),
        _action(
            "qr_credential.resolve_rejected",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Rejected QR token resolution",
        ),
        _action(
            "waitlist.status_update",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Waitlist entry status change",
        ),
        _action(
            "rotation.proposal_action",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Rotation proposal recommended action change",
        ),
        _action(
            "rotation.proposal_status",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Rotation proposal status change",
        ),
        _action(
            "rotation.proposal_delete",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Delete a waitlist rotation proposal",
        ),
        _action(
            "rotation.proposal_bulk_status",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Bulk rotation proposal status change",
        ),
        _action(
            "tour.cycle_transition",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Tour cycle status transition",
        ),
        _action(
            "tour.eoi_key_rotate",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Rotate tour EOI source key id",
        ),
        _action(
            "mfa.enrol",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Confirm TOTP MFA enrolment",
        ),
        _action(
            "mfa.step_up",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Elevate session assurance via TOTP/recovery",
        ),
        _action(
            "seva_demand.create",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Create seva demand row",
        ),
        _action(
            "seva_demand.update",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Update seva demand row",
        ),
        _action(
            "seva_demand.soft_delete",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Soft-delete seva demand row",
        ),
        _action(
            "reports.allocation.export",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Successful allocation report export",
        ),
        _action(
            "reports.allocation.export.denied",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Denied allocation report export attempt",
        ),
        _action(
            "reports.allocation.export.failed",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Failed allocation report export attempt",
        ),
        _action(
            "attendance.export",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Successful attendance export",
        ),
        _action(
            "rotation.export",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Successful rotation export",
        ),
        _action(
            "sangat_attendance.export",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Successful sangat attendance export",
        ),
        _action(
            "user.password_reset.denied",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Denied admin password reset attempt",
        ),
        _action(
            "audit.log.list",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Investigative audit list query (entity or correlation filter)",
        ),
        _action(
            "audit.log.export",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Successful audit evidence export",
        ),
        _action(
            "audit.log.export.denied",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Denied audit evidence export attempt",
        ),
        _action(
            "audit.log.list.denied",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Denied audit evidence list attempt",
        ),
    )
}


COVERAGE_REGISTRY: tuple[CoverageEntry, ...] = (
    CoverageEntry(
        site="app.api.routes.users:admin_reset_password",
        status=CoverageStatus.COVERED,
        action_codes=("user.password_reset",),
    ),
    CoverageEntry(
        site="app.api.routes.users:create_user",
        status=CoverageStatus.COVERED,
        action_codes=("user.create", "user.role_grant"),
    ),
    CoverageEntry(
        site="app.services.auth:grant_national_admin",
        status=CoverageStatus.COVERED,
        action_codes=("user.role_grant", "user.role_grant.system"),
    ),
    CoverageEntry(
        site="scripts/grant_admin:main",
        status=CoverageStatus.COVERED,
        action_codes=("user.create.system", "user.role_grant.system"),
    ),
    CoverageEntry(
        site="app.api.routes.users:grant_role",
        status=CoverageStatus.COVERED,
        action_codes=("user.role_grant",),
    ),
    CoverageEntry(
        site="app.api.routes.users:revoke_role",
        status=CoverageStatus.COVERED,
        action_codes=("user.role_revoke",),
    ),
    CoverageEntry(
        site="app.api.routes.sevadars:update_sevadar",
        status=CoverageStatus.COVERED,
        action_codes=("sevadar.update",),
    ),
    CoverageEntry(
        site="app.services.qr_credentials:issue_qr_credential",
        status=CoverageStatus.COVERED,
        action_codes=("qr_credential.issue",),
    ),
    CoverageEntry(
        site="app.services.qr_credentials:restore_previous_qr_credential",
        status=CoverageStatus.COVERED,
        action_codes=("qr_credential.restore",),
    ),
    CoverageEntry(
        site="app.services.qr_credentials:revoke_qr_credentials",
        status=CoverageStatus.COVERED,
        action_codes=("qr_credential.revoke",),
    ),
    CoverageEntry(
        site="app.services.qr_credentials:resolve_qr_credential",
        status=CoverageStatus.COVERED,
        action_codes=("qr_credential.expire",),
    ),
    CoverageEntry(
        site="app.api.routes.qr_credentials:resolve_qr",
        status=CoverageStatus.COVERED,
        action_codes=("qr_credential.resolve", "qr_credential.resolve_rejected"),
    ),
    CoverageEntry(
        site="app.api.routes.waitlist:update_entry_status",
        status=CoverageStatus.COVERED,
        action_codes=("waitlist.status_update",),
    ),
    CoverageEntry(
        site="app.api.routes.rotation:update_proposal_action",
        status=CoverageStatus.COVERED,
        action_codes=("rotation.proposal_action",),
    ),
    CoverageEntry(
        site="app.api.routes.rotation:update_proposal_status",
        status=CoverageStatus.COVERED,
        action_codes=("rotation.proposal_status",),
    ),
    CoverageEntry(
        site="app.api.routes.rotation:delete_proposal",
        status=CoverageStatus.COVERED,
        action_codes=("rotation.proposal_delete",),
    ),
    CoverageEntry(
        site="app.api.routes.rotation:finalise_all_proposals",
        status=CoverageStatus.COVERED,
        action_codes=("rotation.proposal_bulk_status",),
    ),
    CoverageEntry(
        site="app.api.routes.tour:transition_cycle",
        status=CoverageStatus.COVERED,
        action_codes=("tour.cycle_transition",),
    ),
    CoverageEntry(
        site="app.api.routes.tour:upsert_eoi_source",
        status=CoverageStatus.COVERED,
        action_codes=("tour.eoi_key_rotate",),
    ),
    CoverageEntry(
        site="app.services.mfa_totp:confirm_enrolment",
        status=CoverageStatus.COVERED,
        action_codes=("mfa.enrol",),
    ),
    CoverageEntry(
        site="app.services.mfa_totp:elevate_session",
        status=CoverageStatus.COVERED,
        action_codes=("mfa.step_up",),
    ),
    CoverageEntry(
        site="app.services.seva_demand:create_demand",
        status=CoverageStatus.COVERED,
        action_codes=("seva_demand.create",),
    ),
    CoverageEntry(
        site="app.services.seva_demand:update_demand",
        status=CoverageStatus.COVERED,
        action_codes=("seva_demand.update",),
    ),
    CoverageEntry(
        site="app.services.seva_demand:soft_delete_demand",
        status=CoverageStatus.COVERED,
        action_codes=("seva_demand.soft_delete",),
    ),
    CoverageEntry(
        site="app.services.allocation_report_export:export_allocation_report",
        status=CoverageStatus.COVERED,
        action_codes=(
            "reports.allocation.export",
            "reports.allocation.export.denied",
            "reports.allocation.export.failed",
        ),
    ),
    CoverageEntry(
        site="app.api.routes.attendance:export_attendance_csv",
        status=CoverageStatus.COVERED,
        action_codes=("attendance.export",),
    ),
    CoverageEntry(
        site="app.api.routes.rotation:rotation_exports",
        status=CoverageStatus.COVERED,
        action_codes=("rotation.export",),
    ),
    CoverageEntry(
        site="app.api.routes.sangat_attendance:export_sangat_attendance_csv",
        status=CoverageStatus.COVERED,
        action_codes=("sangat_attendance.export",),
    ),
    CoverageEntry(
        site="app.api.routes.users:admin_reset_password_denied",
        status=CoverageStatus.COVERED,
        action_codes=("user.password_reset.denied",),
    ),
    CoverageEntry(
        site="app.services.audit_history_convergence:converge_audit_history",
        status=CoverageStatus.COVERED,
        action_codes=(),
        note="Package 2 remaps existing audit_log rows; no new action codes emitted",
    ),
    CoverageEntry(
        site="app.alembic.versions.0059_audit_append_only",
        status=CoverageStatus.COVERED,
        action_codes=(),
        note="Package 3 append-only UPDATE/DELETE triggers; INSERT remains writer path",
    ),
    CoverageEntry(
        site="app.api.routes.audit:list_audit_log",
        status=CoverageStatus.COVERED,
        action_codes=("audit.log.list", "audit.log.list.denied"),
    ),
    CoverageEntry(
        site="app.api.routes.audit:export_audit_log",
        status=CoverageStatus.COVERED,
        action_codes=("audit.log.export", "audit.log.export.denied"),
    ),
    # Deferred / gap inventory — not invented audits this slice.
    CoverageEntry(
        site="domain:members",
        status=CoverageStatus.DEFERRED,
        action_codes=(),
        note="No historical member audit_log writers; leave legacy_unknown until writers land",
    ),
    CoverageEntry(
        site="domain:attendance",
        status=CoverageStatus.DEFERRED,
        action_codes=(),
        note="Attendance provenance lives on sevadar_attendance; audit events await Plan 09",
    ),
    CoverageEntry(
        site="domain:documents_protected_reads",
        status=CoverageStatus.GAP,
        action_codes=(),
        note="Protected file/document read evidence is Package 4",
    ),
    CoverageEntry(
        site="domain:cards_qr_lifecycle",
        status=CoverageStatus.DEFERRED,
        action_codes=(),
        note="Card print/wallet lifecycle beyond QR credentials awaits Plans 08/19/22",
    ),
)


def get_action(code: str) -> AuditActionSpec | None:
    return ACTION_CATALOG.get(code)


def require_action(code: str) -> AuditActionSpec:
    spec = get_action(code)
    if spec is None:
        raise ValueError(f"Unregistered audit action: {code}")
    return spec


def covered_action_codes() -> frozenset[str]:
    codes: set[str] = set()
    for entry in COVERAGE_REGISTRY:
        if entry.status is CoverageStatus.COVERED:
            codes.update(entry.action_codes)
    return frozenset(codes)


def deferred_or_gap_sites() -> tuple[CoverageEntry, ...]:
    return tuple(
        e for e in COVERAGE_REGISTRY if e.status in (CoverageStatus.GAP, CoverageStatus.DEFERRED)
    )
