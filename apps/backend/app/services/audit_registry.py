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
            "auth.password.rehash",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Rehash a verified legacy local credential",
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
            "user.activate",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Reactivate a local user principal",
        ),
        _action(
            "user.deactivate",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Deactivate a local user principal",
        ),
        _action(
            "user.status.denied",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Deny a local user status change",
        ),
        _action(
            "user.role_grant",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Grant a role assignment to a user",
        ),
        _action(
            "user.role_grant.denied",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Deny a role assignment to a user",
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
            "user.role_revoke.denied",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Deny revocation of a role assignment from a user",
        ),
        _action(
            "user.role_revoke.system",
            event_class=AuditEventClass.SYSTEM_IMPORT,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            actor_rule=AuditActorRule.SYSTEM,
            default_source=AuditSource.SYSTEM,
            description="Reconcile role assignment history during migration",
        ),
        _action(
            "role.reconcile.system",
            event_class=AuditEventClass.SYSTEM_IMPORT,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            actor_rule=AuditActorRule.SYSTEM,
            default_source=AuditSource.SYSTEM,
            description="Reconcile role ownership during migration",
        ),
        _action(
            "role.create",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Create a custom role",
        ),
        _action(
            "role.clone",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Clone a role into a custom role",
        ),
        _action(
            "role.update",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Update a custom role and its permissions",
        ),
        _action(
            "role.archive",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Archive a custom role",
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
            "sevadar.placement.create",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Create sevadar operational placement at peer centre",
        ),
        _action(
            "sevadar.placement.end",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="End sevadar operational placement",
        ),
        _action(
            "hosted.guest.import",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Import hosted guest profile from cross-deployment handoff",
        ),
        _action(
            "hosted.guest.end",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="End hosted guest visit at ops centre",
        ),
        _action(
            "temp.subject.create",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Create temporary attendance subject",
        ),
        _action(
            "temp.card.issue",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Issue temporary card assignment",
        ),
        _action(
            "temp.attendance.check_in",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Check in temporary attendance subject",
        ),
        _action(
            "temp.card.transition",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Return, revoke or expire temporary card assignment",
        ),
        _action(
            "attendance.import.receive",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Receive and stage an attendance import batch",
        ),
        _action(
            "attendance.import.decision",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Record an attendance reconciliation decision",
        ),
        _action(
            "attendance.import.tag",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Mark or clear the likely contractor tag on an import row",
        ),
        _action(
            "attendance.import.publish",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Publish an intake record to attendance",
        ),
        _action(
            "attendance.import.purge",
            event_class=AuditEventClass.SECURITY_DECISION,
            actor_rule=AuditActorRule.SYSTEM,
            description="Purge retained attendance intake data",
        ),
        _action(
            "temp.subject.purge",
            event_class=AuditEventClass.SECURITY_DECISION,
            actor_rule=AuditActorRule.SYSTEM,
            description="Purge retained temporary attendance subject data",
        ),
        _action(
            "temp.subject.redact",
            event_class=AuditEventClass.SECURITY_DECISION,
            description="Redact an automatically created temporary subject",
        ),
        _action(
            "attendance.import.retention_reject",
            event_class=AuditEventClass.SECURITY_DECISION,
            actor_rule=AuditActorRule.SYSTEM,
            description="Reject expired unresolved attendance intake data",
        ),
        _action(
            "attendance.bulk.preview",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Create bounded attendance bulk assignment preview",
        ),
        _action(
            "attendance.bulk.apply",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Apply bounded attendance bulk assignment",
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
            "qr_credential.preview",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Accepted token-only QR check-in preview",
        ),
        _action(
            "qr_credential.check_out",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Accepted QR credential check-out",
        ),
        _action(
            "qr_credential.resolve_rejected",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Rejected QR token resolution",
        ),
        _action(
            "file.read",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Read protected file evidence",
        ),
        _action(
            "file.read.denied",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Denied protected file read attempt",
        ),
        _action(
            "file.read.failed",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Protected file read failed in storage",
        ),
        _action(
            "check_in_policy.upsert",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Update centre check-in gate policy",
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
            "tour_eoi.guest_review",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Link or unlink a guest Tour EOI after explicit identity review",
        ),
        _action(
            "tour_eoi.settings_update",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Update national Tour EOI feed configuration",
        ),
        _action(
            "tour.eoi_key_rotate",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Rotate tour EOI source key id",
        ),
        _action(
            "tour_allocation.contact_confirm",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Confirm an explicitly reviewed EOI contact to SIMS profile link",
        ),
        _action(
            "tour_allocation.contacts_import",
            event_class=AuditEventClass.SYSTEM_IMPORT,
            description="Import contact details for submitted EOIs in one source location",
        ),
        _action(
            "tour_prashad.change",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Manage tour Prashad registration, passes, admission and distribution",
        ),
        _action(
            "tour_allocation.apply",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Apply approved tour allocations to dated event seva",
        ),
        _action(
            "tour_allocation.availability_export",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Download the protected allocation availability workbook",
        ),
        _action(
            "tour_allocation.availability_review",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Confirm a spreadsheet review of availability without changing seva",
        ),
        _action(
            "tour_allocation.create",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Plan a Tour EOI assignment",
        ),
        _action(
            "tour_allocation.update",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Revise a Tour EOI assignment",
        ),
        _action(
            "tour_allocation.remove",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Remove a Tour EOI assignment",
        ),
        _action(
            "tour_eoi.sync_manual",
            event_class=AuditEventClass.SYSTEM_IMPORT,
            description="Manual refresh of the tour EOI mirror from the tour-eoi service",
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
            "reports.compliance.export",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Successful induction/WWCC compliance report export",
        ),
        _action(
            "reports.compliance.export.denied",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Denied induction/WWCC compliance report export attempt",
        ),
        _action(
            "reports.induction.export",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Successful induction compliance report export",
        ),
        _action(
            "reports.induction.export.denied",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Denied induction compliance report export attempt",
        ),
        _action(
            "reports.certificate.export",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Successful certificate compliance report export",
        ),
        _action(
            "reports.certificate.export.denied",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Denied certificate compliance report export attempt",
        ),
        _action(
            "reports.attendance.export",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Successful sevadar attendance report export",
        ),
        _action(
            "reports.attendance.export.denied",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Denied sevadar attendance report export attempt",
        ),
        _action(
            "reports.seva.export",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Successful seva assignment report export",
        ),
        _action(
            "reports.custom_report.export",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Successful custom report export",
        ),
        _action(
            "reports.custom_report.export.denied",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Denied custom report export attempt",
        ),
        _action(
            "reports.custom_report.export.failed",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Failed custom report export attempt",
        ),
        _action(
            "reports.seva.export.denied",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Denied seva assignment report export attempt",
        ),
        _action(
            "sevadar.export",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Successful sevadar list CSV export",
        ),
        _action(
            "sevadar.export.denied",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Denied sevadar list CSV export attempt",
        ),
        _action(
            "sevadar.export.failed",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Failed sevadar list CSV export attempt",
        ),
        _action(
            "sevadar.profile.export",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Successful sevadar profile PDF export",
        ),
        _action(
            "sevadar.profile.export.denied",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Denied sevadar profile PDF export attempt",
        ),
        _action(
            "sevadar.profile.export.failed",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Failed sevadar profile archive export attempt",
        ),
        _action(
            "sangat.export",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Successful sangat person list CSV export",
        ),
        _action(
            "sangat.export.denied",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Denied sangat person list CSV export attempt",
        ),
        _action(
            "sangat.export.failed",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Failed sangat person list CSV export attempt",
        ),
        _action(
            "family.export",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Successful family/household list CSV export",
        ),
        _action(
            "family.export.denied",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Denied family/household list CSV export attempt",
        ),
        _action(
            "waitlist.export",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Successful waitlist changelist CSV export",
        ),
        _action(
            "waitlist.export.denied",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Denied waitlist changelist CSV export attempt",
        ),
        _action(
            "seva.export",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Successful seva assignment changelist CSV export",
        ),
        _action(
            "seva.export.denied",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Denied seva assignment changelist CSV export attempt",
        ),
        _action(
            "reports.seva.export.failed",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Failed seva assignment report export attempt",
        ),
        _action(
            "id_card.issue",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            retention_class=AuditRetentionClass.OPERATIONAL_V1,
            description="Physical ID card issued into the register",
        ),
        _action(
            "id_card.transition",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            retention_class=AuditRetentionClass.OPERATIONAL_V1,
            description="Physical ID card status transition",
        ),
        _action(
            "id_card.comment",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            retention_class=AuditRetentionClass.OPERATIONAL_V1,
            description="Comment added to a physical ID card",
        ),
        _action(
            "id_card.qr_reset",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            retention_class=AuditRetentionClass.OPERATIONAL_V1,
            description="Physical ID card closed and replaced by a QR code reset",
        ),
        _action(
            "id_card.qr_reset_undo",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            retention_class=AuditRetentionClass.OPERATIONAL_V1,
            description="QR code reset undone; newer ID card cancelled",
        ),
        _action(
            "id_card.reinstate",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            retention_class=AuditRetentionClass.OPERATIONAL_V1,
            description="Revoked ID card reinstated with its original QR code",
        ),
        _action(
            "id_card.issue_new",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            retention_class=AuditRetentionClass.OPERATIONAL_V1,
            description="New ID card issued after a revoked or returned card",
        ),
        _action(
            "id_card.revoke",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            retention_class=AuditRetentionClass.OPERATIONAL_V1,
            description="Physical ID card revoked, voided or replaced",
        ),
        _action(
            "id_card.paper_print.render",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            retention_class=AuditRetentionClass.OPERATIONAL_V1,
            description="Paper Print (PDF) batch rendered without marking cards printed",
        ),
        _action(
            "id_card.badgy_print.render",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            retention_class=AuditRetentionClass.OPERATIONAL_V1,
            description="Badgy workstation package rendered without marking cards printed",
        ),
        _action(
            "id_card.badgy_print.download",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Badgy workstation package downloaded",
        ),
        _action(
            "id_card.qr_image.read",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Printed ID-card QR image read from its batch snapshot",
        ),
        _action(
            "id_card.preflight",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Selected ID-card handoff preflight evaluated",
        ),
        _action(
            "id_card.preflight.denied",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Denied selected ID-card handoff preflight attempt",
        ),
        _action(
            "id_card.preflight.failed",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Failed selected ID-card handoff preflight attempt",
        ),
        _action(
            "id_card.template.create",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            retention_class=AuditRetentionClass.OPERATIONAL_V1,
            description="Centre-scoped ID-card template version created",
        ),
        _action(
            "id_card.template.approve",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            retention_class=AuditRetentionClass.OPERATIONAL_V1,
            description="Centre-scoped ID-card template version approved",
        ),
        _action(
            "attendance.export",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Successful attendance export",
        ),
        _action(
            "attendance.register.export",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Successful attendance register row CSV export",
        ),
        _action(
            "attendance.register.export.denied",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Denied attendance register row CSV export attempt",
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
        # Core domain writers (sangat / sevadar / attendance / waitlist / rotation / ref)
        _action(
            "sangat.create",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Create sangat person",
        ),
        _action(
            "sangat.update",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Update sangat person fields",
        ),
        _action(
            "sangat.family_assign",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Assign sangat person to a family",
        ),
        _action(
            "sangat.duplicate_candidates.review",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            description="Review likely duplicate sangat candidates",
        ),
        _action(
            "sangat.duplicate_candidates.blocked",
            event_class=AuditEventClass.SECURITY_DECISION,
            description="Block very likely duplicate sangat creation",
        ),
        _action(
            "sevadar.duplicate_candidates.blocked",
            event_class=AuditEventClass.SECURITY_DECISION,
            description="Block very likely duplicate sevadar registration",
        ),
        _action(
            "duplicate_review.record",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Record a duplicate review decision",
        ),
        _action(
            "person.delete",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Record a permanent person deletion",
        ),
        _action(
            "duplicate_match_threshold.update",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Change duplicate matching threshold",
        ),
        _action(
            "sevadar.certificate_waive",
            event_class=AuditEventClass.SECURITY_DECISION,
            description="Approve a sevadar certificate check-in waiver",
        ),
        _action(
            "sevadar.certificate_verify",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Mark a sevadar certificate as manually verified",
        ),
        _action(
            "sevadar.certificate_unverify",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Clear manual verification on a sevadar certificate",
        ),
        _action(
            "sevadar.document_upload",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Upload a sevadar named document",
        ),
        _action(
            "sevadar.document_replace",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Replace a sevadar named document slot",
        ),
        _action(
            "sevadar.document_waive",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Waive a sevadar named document requirement",
        ),
        _action(
            "sevadar.document_delete",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Delete or retire a sevadar named document",
        ),
        _action(
            "sevadar.photo_set",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Set or replace a Sevadar profile photo",
        ),
        _action(
            "sevadar.photo_clear",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Clear a Sevadar profile photo",
        ),
        _action(
            "sevadar.certificate_evidence_upload",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Upload protected certificate scan evidence",
        ),
        _action(
            "sevadar.certificate_evidence_replace",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Replace protected certificate scan evidence",
        ),
        _action(
            "sevadar.certificate_evidence_delete",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Delete protected certificate scan evidence",
        ),
        _action(
            "family.create",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Create family household with address",
        ),
        _action(
            "family.update",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Update family household address fields",
        ),
        _action(
            "family.phone_tree_upload",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Upload a household phone-tree form",
        ),
        _action(
            "family.phone_tree_replace",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Replace a household phone-tree form",
        ),
        _action(
            "family.phone_tree_delete",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Remove a household phone-tree form",
        ),
        _action(
            "phone_tree.campaign.create",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Create a phone-tree campaign and frozen caller allocation",
        ),
        _action(
            "phone_tree.campaign.delete",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Permanently delete a phone-tree campaign and its results",
        ),
        _action(
            "phone_tree.files.generate",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            description="Generate encrypted phone-tree caller and master workbooks",
        ),
        _action(
            "phone_tree.results.upload",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Import returned phone-tree caller workbook results",
        ),
        _action(
            "comms.audience.create",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Create a Comms Management audience",
        ),
        _action(
            "comms.audience.update",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Change the settings of a Comms Management audience",
        ),
        _action(
            "comms.list_entry.add",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Add an exclusion or inclusion entry to a Comms Management audience",
        ),
        _action(
            "comms.list_entry.remove",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Remove an exclusion or inclusion entry from a Comms Management audience",
        ),
        _action(
            "comms.preview",
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            description="Preview a Comms Management audience",
        ),
        _action(
            "family.delete",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Delete an empty household",
        ),
        _action(
            "sevadar.create",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Create sevadar from existing sangat",
        ),
        _action(
            "sevadar.register",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Register sevadar (new or linked sangat)",
        ),
        _action(
            "sevadar.subresource_update",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Replace sevadar languages/certs/contacts/suburb",
        ),
        _action(
            "attendance.record",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Record sevadar attendance check-in",
        ),
        _action(
            "attendance.checkout",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Close open sevadar attendance session",
        ),
        _action(
            "attendance.void",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Void sevadar attendance record",
        ),
        _action(
            "attendance.correct",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Correct sevadar attendance via superseding row",
        ),
        _action(
            "attendance.review.submit",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Send a manual attendance entry for approval",
        ),
        _action(
            "attendance.review.approve",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Approve a queued manual attendance entry and write the record",
        ),
        _action(
            "attendance.review.reject",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Reject a queued manual attendance entry",
        ),
        _action(
            "attendance.backdated.record_direct",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Approver saves own back-dated manual attendance",
        ),
        _action(
            "attendance.review_settings.update",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Change manual attendance approval limits",
        ),
        _action(
            "sangat_attendance.create",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Create congregation headcount row",
        ),
        _action(
            "sangat_attendance.update",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Update congregation headcount row",
        ),
        _action(
            "sangat_attendance.delete",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Delete congregation headcount row",
        ),
        _action(
            "waitlist.create",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Create waitlist entry",
        ),
        _action(
            "waitlist.update",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Update waitlist entry non-status fields",
        ),
        _action(
            "waitlist.contact_attempt",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Log waitlist contact attempt",
        ),
        _action(
            "waitlist.remove",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Soft-remove waitlist entry",
        ),
        _action(
            "rotation.cycle_create",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Create rotation cycle",
        ),
        _action(
            "rotation.cycle_start",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Start rotation cycle (DRAFT to IN_REVIEW)",
        ),
        _action(
            "rotation.cycle_confirm",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Confirm rotation cycle",
        ),
        _action(
            "rotation.cycle_delete",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Hard-delete rotation cycle",
        ),
        _action(
            "rotation.proposals_generate",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Bulk-generate KEEP proposals for a cycle",
        ),
        _action(
            "rotation.proposal_add",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Manually add rotation proposal",
        ),
        _action(
            "rotation.proposal_delete",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Delete waitlist-sourced rotation proposal",
        ),
        _action(
            "rotation.intake_waitlist",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Intake waitlist entries as NEW proposals",
        ),
        _action(
            "rotation.finalise_all",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Bulk-finalise draft proposals in a cycle",
        ),
        _action(
            "rotation.proposal_update",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Update rotation proposal non-action fields",
        ),
        _action(
            "rotation.feedback_submit",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Submit or update lead feedback",
        ),
        _action(
            "rotation.feedback_upload",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Bulk upload lead feedback spreadsheet",
        ),
        _action(
            "seva.create",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Create seva assignment",
        ),
        _action(
            "seva.update",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Update or finish seva assignment",
        ),
        _action(
            "centre.create",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Create centre reference row",
        ),
        _action(
            "centre.update",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Update centre reference row",
        ),
        _action(
            "centre.deactivate",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Deactivate centre reference row",
        ),
        _action(
            "certificate_type.create",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Create certificate type reference row",
        ),
        _action(
            "certificate_type.update",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Update certificate type reference row",
        ),
        _action(
            "document_type.create",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Create sevadar document type reference row",
        ),
        _action(
            "document_type.update",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Update sevadar document type reference row",
        ),
        _action(
            "suburb.create",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Create suburb reference row",
        ),
        _action(
            "suburb.update",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Update suburb reference row",
        ),
        _action(
            "suburb.delete",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Delete suburb reference row",
        ),
        _action(
            "auth.login",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Successful local session login",
        ),
        _action(
            "auth.logout",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Local session logout (single or all sessions)",
        ),
        _action(
            "user.password_self_change",
            event_class=AuditEventClass.SECURITY_DECISION,
            redaction_policy="security-v2",
            retention_class=AuditRetentionClass.SECURITY_V1,
            description="Self-service local credential change",
        ),
        _action(
            "seva_area.create",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Create seva area taxonomy node",
        ),
        _action(
            "seva_area.update",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Update seva area taxonomy node",
        ),
        _action(
            "event.create",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Create centre event",
        ),
        _action(
            "event.update",
            event_class=AuditEventClass.DOMAIN_CHANGE,
            description="Update or deactivate centre event",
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
        site="app.api.routes.users:update_user_status",
        status=CoverageStatus.COVERED,
        action_codes=("user.activate", "user.deactivate", "user.status.denied"),
    ),
    CoverageEntry(
        site="app.alembic.versions.0113_role_history_integrity",
        status=CoverageStatus.DEFERRED,
        action_codes=("user.role_revoke.system",),
        note="Migration writes system audit rows with direct SQL during upgrade.",
    ),
    CoverageEntry(
        site="app.alembic.versions.0112_role_owner_centre_integrity",
        status=CoverageStatus.DEFERRED,
        action_codes=("role.reconcile.system",),
        note="Migration writes system audit rows with direct SQL during upgrade.",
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
        site="app.api.routes.users:assign_role",
        status=CoverageStatus.COVERED,
        action_codes=("user.role_grant", "user.role_grant.denied"),
    ),
    CoverageEntry(
        site="app.api.routes.users:set_role_centres",
        status=CoverageStatus.COVERED,
        action_codes=(
            "user.role_grant",
            "user.role_grant.denied",
            "user.role_revoke",
            "user.role_revoke.denied",
        ),
    ),
    CoverageEntry(
        site="app.api.routes.users:revoke_role",
        status=CoverageStatus.COVERED,
        action_codes=("user.role_revoke", "user.role_revoke.denied"),
    ),
    CoverageEntry(
        site="app.api.routes.roles:create_role",
        status=CoverageStatus.COVERED,
        action_codes=("role.create",),
    ),
    CoverageEntry(
        site="app.api.routes.roles:clone_role",
        status=CoverageStatus.COVERED,
        action_codes=("role.clone",),
    ),
    CoverageEntry(
        site="app.api.routes.roles:update_role",
        status=CoverageStatus.COVERED,
        action_codes=("role.update",),
    ),
    CoverageEntry(
        site="app.api.routes.roles:archive_role",
        status=CoverageStatus.COVERED,
        action_codes=("role.archive",),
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
        site="app.api.routes.qr_credentials:check_in_qr",
        status=CoverageStatus.COVERED,
        action_codes=(
            "attendance.record",
            "qr_credential.resolve",
            "qr_credential.resolve_rejected",
        ),
    ),
    CoverageEntry(
        site="app.api.routes.qr_credentials:check_out_qr",
        status=CoverageStatus.COVERED,
        action_codes=(
            "attendance.checkout",
            "qr_credential.check_out",
            "qr_credential.resolve_rejected",
        ),
    ),
    CoverageEntry(
        site="app.api.routes.waitlist:update_waitlist_entry",
        status=CoverageStatus.COVERED,
        action_codes=("waitlist.status_update", "waitlist.update", "sangat.update"),
    ),
    CoverageEntry(
        site="app.api.routes.waitlist:add_to_waitlist",
        status=CoverageStatus.COVERED,
        action_codes=("waitlist.create",),
    ),
    CoverageEntry(
        site="app.api.routes.waitlist:log_contact_attempt",
        status=CoverageStatus.COVERED,
        action_codes=("waitlist.contact_attempt",),
    ),
    CoverageEntry(
        site="app.api.routes.rotation:update_proposal",
        status=CoverageStatus.COVERED,
        action_codes=("rotation.proposal_action", "rotation.proposal_update"),
    ),
    CoverageEntry(
        site="app.api.routes.rotation:finalise_proposal",
        status=CoverageStatus.COVERED,
        action_codes=("rotation.proposal_status",),
    ),
    CoverageEntry(
        site="app.api.routes.rotation:create_cycle",
        status=CoverageStatus.COVERED,
        action_codes=("rotation.cycle_create",),
    ),
    CoverageEntry(
        site="app.api.routes.rotation:start_cycle",
        status=CoverageStatus.COVERED,
        action_codes=("rotation.cycle_start",),
    ),
    CoverageEntry(
        site="app.api.routes.rotation:confirm_cycle",
        status=CoverageStatus.COVERED,
        action_codes=("rotation.cycle_confirm",),
    ),
    CoverageEntry(
        site="app.api.routes.rotation:delete_cycle",
        status=CoverageStatus.COVERED,
        action_codes=("rotation.cycle_delete",),
    ),
    CoverageEntry(
        site="app.services.rotation_service:generate_proposals_for_cycle",
        status=CoverageStatus.COVERED,
        action_codes=("rotation.proposals_generate",),
    ),
    CoverageEntry(
        site="app.api.routes.rotation:add_proposal",
        status=CoverageStatus.COVERED,
        action_codes=("rotation.proposal_add",),
    ),
    CoverageEntry(
        site="app.api.routes.rotation:delete_proposal",
        status=CoverageStatus.COVERED,
        action_codes=("rotation.proposal_delete",),
    ),
    CoverageEntry(
        site="app.api.routes.rotation:intake_waitlist",
        status=CoverageStatus.COVERED,
        action_codes=("rotation.intake_waitlist",),
    ),
    CoverageEntry(
        site="app.api.routes.rotation:finalise_all_proposals",
        status=CoverageStatus.COVERED,
        action_codes=("rotation.finalise_all",),
    ),
    CoverageEntry(
        site="app.api.routes.rotation:submit_feedback",
        status=CoverageStatus.COVERED,
        action_codes=("rotation.feedback_submit",),
    ),
    CoverageEntry(
        site="app.api.routes.rotation:upload_feedback",
        status=CoverageStatus.COVERED,
        action_codes=("rotation.feedback_upload",),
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
        site="app.api.routes.tour_allocation_guests:review_guest",
        status=CoverageStatus.COVERED,
        action_codes=("tour_eoi.guest_review",),
    ),
    CoverageEntry(
        site="app.api.routes.tour:upsert_eoi_source",
        status=CoverageStatus.COVERED,
        action_codes=("tour.eoi_key_rotate",),
    ),
    CoverageEntry(
        site="app.services.tour_contact_matches:confirm",
        status=CoverageStatus.COVERED,
        action_codes=("tour_allocation.contact_confirm",),
    ),
    CoverageEntry(
        site="app.services.tour_allocation_contacts:import_contacts",
        status=CoverageStatus.COVERED,
        action_codes=("tour_allocation.contacts_import",),
    ),
    CoverageEntry(
        site="app.services.tour_event_seva:confirm",
        status=CoverageStatus.COVERED,
        action_codes=("tour_allocation.apply", "seva.create"),
    ),
    CoverageEntry(
        site="app.services.tour_allocation:add",
        status=CoverageStatus.COVERED,
        action_codes=("tour_allocation.create",),
    ),
    CoverageEntry(
        site="app.services.tour_availability:download",
        status=CoverageStatus.COVERED,
        action_codes=("tour_allocation.availability_export",),
    ),
    CoverageEntry(
        site="app.services.tour_availability:confirm",
        status=CoverageStatus.COVERED,
        action_codes=("tour_allocation.availability_review",),
    ),
    CoverageEntry(
        site="app.services.tour_allocation:revise",
        status=CoverageStatus.COVERED,
        action_codes=("tour_allocation.update",),
    ),
    CoverageEntry(
        site="app.services.tour_allocation:remove",
        status=CoverageStatus.COVERED,
        action_codes=("tour_allocation.remove",),
    ),
    CoverageEntry(
        site="app.services.tour_eoi_settings:save_settings",
        status=CoverageStatus.COVERED,
        action_codes=("tour_eoi.settings_update",),
    ),
    CoverageEntry(
        site="app.services.tour_eoi_sync:run_sync",
        status=CoverageStatus.COVERED,
        action_codes=("tour_eoi.sync_manual",),
        note="Manual runs only (POST /tour-eoi/sync); scheduled runs are recorded as sync runs",
    ),
    CoverageEntry(
        site="app.services.mfa_totp:confirm_enrol",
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
        site="app.services.compliance_report:build_compliance_export",
        status=CoverageStatus.COVERED,
        action_codes=("reports.compliance.export", "reports.compliance.export.denied"),
    ),
    CoverageEntry(
        site="app.services.induction_report:build_induction_export",
        status=CoverageStatus.COVERED,
        action_codes=("reports.induction.export", "reports.induction.export.denied"),
    ),
    CoverageEntry(
        site="app.services.certificate_report:build_certificate_export",
        status=CoverageStatus.COVERED,
        action_codes=("reports.certificate.export", "reports.certificate.export.denied"),
    ),
    CoverageEntry(
        site="app.services.sevadar_attendance_report:build_sevadar_attendance_export",
        status=CoverageStatus.COVERED,
        action_codes=(
            "reports.attendance.export",
            "reports.attendance.export.denied",
        ),
    ),
    CoverageEntry(
        site="app.services.custom_report_export:build_custom_report_export",
        status=CoverageStatus.COVERED,
        action_codes=(
            "reports.custom_report.export",
            "reports.custom_report.export.denied",
            "reports.custom_report.export.failed",
        ),
    ),
    CoverageEntry(
        site="app.services.seva_report:build_seva_export",
        status=CoverageStatus.COVERED,
        action_codes=(
            "reports.seva.export",
            "reports.seva.export.denied",
            "reports.seva.export.failed",
        ),
    ),
    CoverageEntry(
        site="app.services.sevadar_list_export:build_sevadar_list_export",
        status=CoverageStatus.COVERED,
        action_codes=(
            "sevadar.export",
            "sevadar.export.denied",
        ),
    ),
    CoverageEntry(
        site="app.services.sevadar_profile_export:build_sevadar_profile_export",
        status=CoverageStatus.COVERED,
        action_codes=(
            "sevadar.profile.export",
            "sevadar.profile.export.denied",
        ),
    ),
    CoverageEntry(
        site="app.services.sangat_list_export:build_sangat_list_export",
        status=CoverageStatus.COVERED,
        action_codes=(
            "sangat.export",
            "sangat.export.denied",
        ),
    ),
    CoverageEntry(
        site="app.services.family_list_export:build_family_list_export",
        status=CoverageStatus.COVERED,
        action_codes=(
            "family.export",
            "family.export.denied",
        ),
    ),
    CoverageEntry(
        site="app.services.waitlist_list_export:build_waitlist_list_export",
        status=CoverageStatus.COVERED,
        action_codes=(
            "waitlist.export",
            "waitlist.export.denied",
        ),
    ),
    CoverageEntry(
        site="app.services.seva_assignment_list_export:build_seva_assignment_list_export",
        status=CoverageStatus.COVERED,
        action_codes=(
            "seva.export",
            "seva.export.denied",
        ),
    ),
    CoverageEntry(
        site="app.services.id_cards:create_initial_card",
        status=CoverageStatus.COVERED,
        action_codes=("id_card.issue",),
    ),
    CoverageEntry(
        site="app.services.card_lifecycle:reset_card_qr",
        status=CoverageStatus.COVERED,
        action_codes=("id_card.qr_reset",),
    ),
    CoverageEntry(
        site="app.services.card_lifecycle:undo_card_qr_reset",
        status=CoverageStatus.COVERED,
        action_codes=("id_card.qr_reset_undo",),
    ),
    CoverageEntry(
        site="app.services.card_revocation:reinstate_card",
        status=CoverageStatus.COVERED,
        action_codes=("id_card.reinstate",),
    ),
    CoverageEntry(
        site="app.services.card_revocation:issue_new_card",
        status=CoverageStatus.COVERED,
        action_codes=("id_card.issue_new",),
    ),
    CoverageEntry(
        site="app.services.id_cards:transition_id_card",
        status=CoverageStatus.COVERED,
        action_codes=("id_card.transition", "id_card.revoke"),
    ),
    CoverageEntry(
        site="app.services.card_comments:_write_comment",
        status=CoverageStatus.COVERED,
        action_codes=("id_card.comment",),
    ),
    CoverageEntry(
        site="app.services.id_card_paper_print:render_paper_print",
        status=CoverageStatus.COVERED,
        action_codes=("id_card.paper_print.render",),
    ),
    CoverageEntry(
        site="app.services.id_card_badgy:render_badgy_print",
        status=CoverageStatus.COVERED,
        action_codes=("id_card.badgy_print.render",),
    ),
    CoverageEntry(
        site="app.api.routes.id_cards:badgy_print",
        status=CoverageStatus.COVERED,
        action_codes=("id_card.badgy_print.download",),
    ),
    CoverageEntry(
        site="app.api.routes.id_cards:get_card_qr_image",
        status=CoverageStatus.COVERED,
        action_codes=("id_card.qr_image.read",),
    ),
    CoverageEntry(
        site="app.api.routes.bulk_operations:export_selected_sevadar_profiles",
        status=CoverageStatus.COVERED,
        action_codes=("sevadar.profile.export.failed",),
    ),
    CoverageEntry(
        site="app.api.routes.bulk_operations:export_selected_sangat_csv",
        status=CoverageStatus.COVERED,
        action_codes=("sangat.export.failed",),
    ),
    CoverageEntry(
        site="app.api.routes.bulk_operations:export_selected_sevadar_csv",
        status=CoverageStatus.COVERED,
        action_codes=("sevadar.export.failed",),
    ),
    CoverageEntry(
        site="app.api.routes.attendance:export_attendance_csv",
        status=CoverageStatus.COVERED,
        action_codes=("attendance.export",),
    ),
    CoverageEntry(
        site="app.services.attendance_register_export:build_attendance_register_export",
        status=CoverageStatus.COVERED,
        action_codes=(
            "attendance.register.export",
            "attendance.register.export.denied",
        ),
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
        site="app.api.routes.rotation:_record_rotation_export",
        status=CoverageStatus.COVERED,
        action_codes=("rotation.export",),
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
    CoverageEntry(
        site="app.api.routes.sangat:create_sangat",
        status=CoverageStatus.COVERED,
        action_codes=("sangat.create", "family.create", "sangat.family_assign"),
    ),
    CoverageEntry(
        site="app.api.routes.sangat:update_sangat",
        status=CoverageStatus.COVERED,
        action_codes=("sangat.update", "waitlist.create", "waitlist.remove"),
    ),
    CoverageEntry(
        site="app.api.routes.sangat:assign_family",
        status=CoverageStatus.COVERED,
        action_codes=("sangat.family_assign", "family.create"),
    ),
    CoverageEntry(
        site="app.services.family_household:create_family",
        status=CoverageStatus.COVERED,
        action_codes=("family.create",),
    ),
    CoverageEntry(
        site="app.services.family_household:set_family_suburb_for_sangat",
        status=CoverageStatus.COVERED,
        action_codes=("family.update", "family.create", "sangat.family_assign"),
    ),
    CoverageEntry(
        site="app.api.routes.sangat:upload_family_phone_tree",
        status=CoverageStatus.COVERED,
        action_codes=("family.phone_tree_upload", "family.phone_tree_replace"),
    ),
    CoverageEntry(
        site="app.api.routes.sangat:delete_family_phone_tree",
        status=CoverageStatus.COVERED,
        action_codes=("family.phone_tree_delete",),
    ),
    CoverageEntry(
        site="app.api.routes.phone_tree:create_campaign",
        status=CoverageStatus.COVERED,
        action_codes=("phone_tree.campaign.create",),
    ),
    CoverageEntry(
        site="app.api.routes.phone_tree:delete_campaign",
        status=CoverageStatus.COVERED,
        action_codes=("phone_tree.campaign.delete",),
    ),
    CoverageEntry(
        site="app.api.routes.phone_tree:generate_campaign_files",
        status=CoverageStatus.COVERED,
        action_codes=("phone_tree.files.generate",),
    ),
    CoverageEntry(
        site="app.api.routes.phone_tree:upload_completed_files",
        status=CoverageStatus.COVERED,
        action_codes=("phone_tree.results.upload",),
    ),
    CoverageEntry(
        site="app.api.routes.comms:create_audience",
        status=CoverageStatus.COVERED,
        action_codes=("comms.audience.create",),
    ),
    CoverageEntry(
        site="app.api.routes.comms:update_audience",
        status=CoverageStatus.COVERED,
        action_codes=("comms.audience.update",),
    ),
    CoverageEntry(
        site="app.api.routes.comms:add_entry",
        status=CoverageStatus.COVERED,
        action_codes=("comms.list_entry.add",),
    ),
    CoverageEntry(
        site="app.api.routes.comms:remove_entry",
        status=CoverageStatus.COVERED,
        action_codes=("comms.list_entry.remove",),
    ),
    CoverageEntry(
        site="app.api.routes.comms:preview_audience",
        status=CoverageStatus.COVERED,
        action_codes=("comms.preview",),
    ),
    CoverageEntry(
        site="app.api.routes.sevadars:upload_sevadar_photo",
        status=CoverageStatus.COVERED,
        action_codes=("sevadar.photo_set",),
    ),
    CoverageEntry(
        site="app.api.routes.sevadars:delete_sevadar_photo",
        status=CoverageStatus.COVERED,
        action_codes=("sevadar.photo_clear",),
    ),
    CoverageEntry(
        site="app.api.routes.sevadar_documents:upload_sevadar_document",
        status=CoverageStatus.COVERED,
        action_codes=("sevadar.document_upload", "sevadar.document_replace"),
    ),
    CoverageEntry(
        site="app.api.routes.sevadar_documents:waive_sevadar_document",
        status=CoverageStatus.COVERED,
        action_codes=("sevadar.document_waive",),
    ),
    CoverageEntry(
        site="app.api.routes.sevadar_documents:delete_sevadar_document",
        status=CoverageStatus.COVERED,
        action_codes=("sevadar.document_delete",),
    ),
    CoverageEntry(
        site="app.api.routes.sevadars:upload_certificate_evidence",
        status=CoverageStatus.COVERED,
        action_codes=(
            "sevadar.certificate_evidence_upload",
            "sevadar.certificate_evidence_replace",
        ),
    ),
    CoverageEntry(
        site="app.api.routes.sevadars:delete_certificate_evidence",
        status=CoverageStatus.COVERED,
        action_codes=("sevadar.certificate_evidence_delete",),
    ),
    CoverageEntry(
        site="app.api.routes.sevadars:verify_sevadar_certificate",
        status=CoverageStatus.COVERED,
        action_codes=("sevadar.certificate_verify",),
    ),
    CoverageEntry(
        site="app.api.routes.sevadars:unverify_sevadar_certificate",
        status=CoverageStatus.COVERED,
        action_codes=("sevadar.certificate_unverify",),
    ),
    CoverageEntry(
        site="app.api.routes.sevadars:create_sevadar",
        status=CoverageStatus.COVERED,
        action_codes=("sevadar.create",),
    ),
    CoverageEntry(
        site="app.api.routes.sevadars:register_sevadar",
        status=CoverageStatus.COVERED,
        action_codes=("sevadar.register",),
    ),
    CoverageEntry(
        site="app.api.routes.sevadars:update_sevadar",
        status=CoverageStatus.COVERED,
        action_codes=("sevadar.subresource_update",),
        note="Sub-resource replaces on update_sevadar; scalars use sevadar.update",
    ),
    CoverageEntry(
        site="app.api.routes.sevadars:create_sevadar_placement",
        status=CoverageStatus.COVERED,
        action_codes=("sevadar.placement.create",),
    ),
    CoverageEntry(
        site="app.api.routes.sevadars:end_sevadar_placement",
        status=CoverageStatus.COVERED,
        action_codes=("sevadar.placement.end",),
    ),
    CoverageEntry(
        site="app.services.guest_handoff:import_hosted_guest",
        status=CoverageStatus.COVERED,
        action_codes=("hosted.guest.import",),
    ),
    CoverageEntry(
        site="app.services.guest_handoff:end_hosted_guest",
        status=CoverageStatus.COVERED,
        action_codes=("hosted.guest.end",),
    ),
    CoverageEntry(
        site="app.services.temporary_subject:create_temporary_subject",
        status=CoverageStatus.COVERED,
        action_codes=("temp.subject.create",),
    ),
    CoverageEntry(
        site="app.services.temporary_subject:issue_temporary_card",
        status=CoverageStatus.COVERED,
        action_codes=("temp.card.issue",),
    ),
    CoverageEntry(
        site="app.services.temporary_subject:check_in_temporary_subject",
        status=CoverageStatus.COVERED,
        action_codes=("temp.attendance.check_in",),
    ),
    CoverageEntry(
        site="app.services.attendance_write:insert_manual_attendance",
        status=CoverageStatus.COVERED,
        action_codes=("attendance.record",),
    ),
    CoverageEntry(
        site="app.services.attendance_write:insert_qr_attendance",
        status=CoverageStatus.COVERED,
        action_codes=("attendance.record",),
    ),
    CoverageEntry(
        site="app.api.routes.attendance:record_attendance",
        status=CoverageStatus.COVERED,
        action_codes=("attendance.record", "attendance.backdated.record_direct"),
    ),
    CoverageEntry(
        site="app.api.routes.attendance:submit_attendance_review",
        status=CoverageStatus.COVERED,
        action_codes=("attendance.review.submit",),
    ),
    CoverageEntry(
        site="app.services.attendance_review:submit_review_entry",
        status=CoverageStatus.COVERED,
        action_codes=("attendance.review.submit",),
    ),
    CoverageEntry(
        site="app.services.attendance_review:approve_entry",
        status=CoverageStatus.COVERED,
        action_codes=("attendance.review.approve",),
    ),
    CoverageEntry(
        site="app.services.attendance_review:reject_entry",
        status=CoverageStatus.COVERED,
        action_codes=("attendance.review.reject",),
    ),
    CoverageEntry(
        site="app.services.attendance_review:record_direct_backdated",
        status=CoverageStatus.COVERED,
        action_codes=("attendance.backdated.record_direct",),
    ),
    CoverageEntry(
        site="app.services.attendance_review:set_review_settings",
        status=CoverageStatus.COVERED,
        action_codes=("attendance.review_settings.update",),
    ),
    CoverageEntry(
        site="app.api.routes.attendance:checkout_attendance",
        status=CoverageStatus.COVERED,
        action_codes=("attendance.checkout",),
    ),
    CoverageEntry(
        site="app.api.routes.attendance:void_attendance",
        status=CoverageStatus.COVERED,
        action_codes=("attendance.void",),
    ),
    CoverageEntry(
        site="app.api.routes.attendance:correct_attendance",
        status=CoverageStatus.COVERED,
        action_codes=("attendance.correct",),
    ),
    CoverageEntry(
        site="app.api.routes.sangat_attendance:create_sangat_attendance",
        status=CoverageStatus.COVERED,
        action_codes=("sangat_attendance.create",),
    ),
    CoverageEntry(
        site="app.api.routes.sangat_attendance:update_sangat_attendance",
        status=CoverageStatus.COVERED,
        action_codes=("sangat_attendance.update",),
    ),
    CoverageEntry(
        site="app.api.routes.sangat_attendance:delete_sangat_attendance",
        status=CoverageStatus.COVERED,
        action_codes=("sangat_attendance.delete",),
    ),
    CoverageEntry(
        site="app.services.seva_service:create_seva_for_sevadar",
        status=CoverageStatus.COVERED,
        action_codes=("seva.create",),
    ),
    CoverageEntry(
        site="app.services.seva_service:update_seva",
        status=CoverageStatus.COVERED,
        action_codes=("seva.update",),
    ),
    CoverageEntry(
        site="app.api.routes.centres:create_centre",
        status=CoverageStatus.COVERED,
        action_codes=("centre.create",),
    ),
    CoverageEntry(
        site="app.api.routes.centres:update_centre",
        status=CoverageStatus.COVERED,
        action_codes=("centre.update", "centre.deactivate"),
    ),
    CoverageEntry(
        site="app.api.routes.sangat:review_duplicate_candidates",
        status=CoverageStatus.COVERED,
        action_codes=(
            "sangat.duplicate_candidates.review",
            "sangat.duplicate_candidates.blocked",
            "duplicate_review.record",
            "duplicate_match_threshold.update",
        ),
    ),
    CoverageEntry(
        site="app.api.routes.sevadars:register_sevadar",
        status=CoverageStatus.COVERED,
        action_codes=("sevadar.duplicate_candidates.blocked", "sevadar.certificate_waive"),
    ),
    CoverageEntry(
        site="app.api.routes.certificate_types:create_certificate_type",
        status=CoverageStatus.COVERED,
        action_codes=("certificate_type.create",),
    ),
    CoverageEntry(
        site="app.api.routes.certificate_types:update_certificate_type",
        status=CoverageStatus.COVERED,
        action_codes=("certificate_type.update",),
    ),
    CoverageEntry(
        site="app.api.routes.sevadar_documents:create_document_type",
        status=CoverageStatus.COVERED,
        action_codes=("document_type.create",),
    ),
    CoverageEntry(
        site="app.api.routes.sevadar_documents:update_document_type",
        status=CoverageStatus.COVERED,
        action_codes=("document_type.update",),
    ),
    CoverageEntry(
        site="app.api.routes.suburbs:create_suburb",
        status=CoverageStatus.COVERED,
        action_codes=("suburb.create",),
    ),
    CoverageEntry(
        site="app.api.routes.suburbs:update_suburb",
        status=CoverageStatus.COVERED,
        action_codes=("suburb.update",),
    ),
    CoverageEntry(
        site="app.api.routes.suburbs:delete_suburb",
        status=CoverageStatus.COVERED,
        action_codes=("suburb.delete",),
    ),
    CoverageEntry(
        site="app.services.local_auth:create_session",
        status=CoverageStatus.COVERED,
        action_codes=("auth.login",),
    ),
    CoverageEntry(
        site="app.api.routes.auth:logout",
        status=CoverageStatus.COVERED,
        action_codes=("auth.logout",),
    ),
    CoverageEntry(
        site="app.api.routes.auth:logout_all",
        status=CoverageStatus.COVERED,
        action_codes=("auth.logout",),
    ),
    CoverageEntry(
        site="app.api.routes.auth:change_password",
        status=CoverageStatus.COVERED,
        action_codes=("user.password_self_change",),
    ),
    CoverageEntry(
        site="app.api.routes.seva_areas:create_seva_area",
        status=CoverageStatus.COVERED,
        action_codes=("seva_area.create",),
    ),
    CoverageEntry(
        site="app.api.routes.seva_areas:update_seva_area",
        status=CoverageStatus.COVERED,
        action_codes=("seva_area.update",),
    ),
    CoverageEntry(
        site="app.api.routes.events:create_event",
        status=CoverageStatus.COVERED,
        action_codes=("event.create",),
    ),
    CoverageEntry(
        site="app.api.routes.events:update_event",
        status=CoverageStatus.COVERED,
        action_codes=("event.update",),
    ),
    # Remaining deferred / gap inventory
    CoverageEntry(
        site="domain:documents_protected_reads",
        status=CoverageStatus.COVERED,
        action_codes=(
            "sevadar.certificate_evidence_upload",
            "sevadar.certificate_evidence_replace",
            "sevadar.certificate_evidence_delete",
            "sevadar.document_upload",
            "sevadar.document_replace",
            "sevadar.document_delete",
            "file.read",
            "file.read.denied",
            "file.read.failed",
        ),
        note=(
            "Plan 09b: upload/replace/delete and protected GET /files/{id} "
            "reads are audited; centre + permission checks remain enforced"
        ),
    ),
    CoverageEntry(
        site="domain:cards_qr_lifecycle",
        status=CoverageStatus.DEFERRED,
        action_codes=(),
        note="Card print/wallet lifecycle beyond QR credentials awaits Plans 08/19/22",
    ),
    CoverageEntry(
        site="domain:reference_seed_only",
        status=CoverageStatus.DEFERRED,
        action_codes=(),
        note="Suburbs/postcodes/languages/countries have no write APIs (seed/migrate only)",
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
