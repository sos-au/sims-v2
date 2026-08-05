"""Plan 10 Package 2 — converge legacy ``audit_log`` actions without inventing facts.

Deterministic remaps only. Ambiguous or out-of-catalog rows stay as-is with
``source=UNKNOWN`` / legacy redaction policies from migration 0037 and are
reported as ``legacy_unknown`` by :func:`reconcile_audit_history`.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import text
from sqlmodel import Session

from app.services.audit_append_only import assert_audit_log_mutable
from app.services.audit_contract import AuditEventClass
from app.services.audit_registry import ACTION_CATALOG, get_action

# Rows remapped (or already catalog-aligned) by Package 2 carry schema_version >= 2.
CONVERGED_SCHEMA_VERSION = 2
LEGACY_UNKNOWN_MARKER = "legacy_unknown"

# (entity_type, legacy_action, field|None) → catalog action code.
# More specific field keys win over field=None. Never invents actor/source.
_LEGACY_ACTION_MAP: dict[tuple[str, str, str | None], str] = {
    ("user", "password_reset", None): "user.password_reset",
    ("user", "grant", None): "user.role_grant",
    ("user", "revoke", None): "user.role_revoke",
    ("user", "credential.change", None): "user.credential_change",
    ("sevadar", "update", None): "sevadar.update",
    # Subject remains sevadar id; QR credential table holds digest history separately.
    ("sevadar", "qr_code.regenerate", None): "qr_credential.issue",
    ("sevadar", "qr_code.revert", None): "qr_credential.restore",
    ("waitlist_entry", "update", "status"): "waitlist.status_update",
    ("waitlist_entry", "update", None): "waitlist.status_update",
    ("rotation_proposal", "update", "action"): "rotation.proposal_action",
    ("rotation_proposal", "update", "status"): "rotation.proposal_status",
    ("tour_cycle", "transition", None): "tour.cycle_transition",
    ("tour_eoi_source", "key_rotate", None): "tour.eoi_key_rotate",
    ("mfa_factor", "enrol", None): "mfa.enrol",
    ("auth_session", "step_up", None): "mfa.step_up",
}


@dataclass(frozen=True)
class ConvergenceDecision:
    target_action: str
    event_class: AuditEventClass
    mapped: bool
    note: str = ""


@dataclass
class AuditHistoryReconcileReport:
    total_rows: int = 0
    converged_rows: int = 0
    catalog_aligned_rows: int = 0
    legacy_unknown_rows: int = 0
    null_actor_rows: int = 0
    orphan_centre_rows: int = 0
    by_entity_action: dict[str, int] = field(default_factory=dict)
    legacy_unknown_keys: list[str] = field(default_factory=list)
    domain_projections: tuple[str, ...] = (
        "audit_log (canonical)",
        "qr_credential (append-only credential lifecycle)",
        "external_identifier_alias (versioned identifiers)",
        "sevadar_attendance provenance columns (Plan 09)",
        "file headshot derivatives (Plan 08)",
    )


def resolve_legacy_action(
    *,
    entity_type: str,
    action: str,
    field: str | None = None,
) -> ConvergenceDecision | None:
    """Return a remap when deterministic; None when already catalog-aligned or unknown."""
    if action in ACTION_CATALOG:
        spec = ACTION_CATALOG[action]
        return ConvergenceDecision(
            target_action=action,
            event_class=spec.event_class,
            mapped=False,
            note="already_catalog",
        )
    for key in ((entity_type, action, field), (entity_type, action, None)):
        target = _LEGACY_ACTION_MAP.get(key)
        if target is None:
            continue
        spec = get_action(target)
        if spec is None:
            raise ValueError(f"Convergence map targets unregistered action: {target}")
        return ConvergenceDecision(
            target_action=target,
            event_class=spec.event_class,
            mapped=True,
            note=f"mapped_from:{action}",
        )
    return None


def legacy_action_map() -> dict[tuple[str, str, str | None], str]:
    return dict(_LEGACY_ACTION_MAP)


def apply_convergence_to_row(
    *,
    entity_type: str,
    action: str,
    field: str | None,
    event_class: str,
    schema_version: int,
) -> dict[str, Any] | None:
    """Return column updates for one row, or None when no change is required."""
    decision = resolve_legacy_action(entity_type=entity_type, action=action, field=field)
    if decision is None:
        return None
    updates: dict[str, Any] = {}
    if decision.mapped and decision.target_action != action:
        updates["action"] = decision.target_action
    if event_class != decision.event_class.value:
        updates["event_class"] = decision.event_class.value
    if schema_version < CONVERGED_SCHEMA_VERSION:
        updates["schema_version"] = CONVERGED_SCHEMA_VERSION
    return updates or None


def converge_audit_history(db: Session) -> AuditHistoryReconcileReport:
    """Remap unambiguous legacy actions in-place. Does not invent actor/source."""
    assert_audit_log_mutable(db)
    rows = db.execute(
        text(
            "SELECT id, entity_type, entity_id, action, field, event_class, "
            "schema_version, created_by, centre_id FROM audit_log"
        )
    ).all()
    remapped = 0
    for row in rows:
        updates = apply_convergence_to_row(
            entity_type=row.entity_type,
            action=row.action,
            field=row.field,
            event_class=row.event_class,
            schema_version=int(row.schema_version or 1),
        )
        if not updates:
            continue
        sets = ", ".join(f"{col} = :{col}" for col in updates)
        db.execute(
            text(f"UPDATE audit_log SET {sets} WHERE id = :id"),
            {**updates, "id": row.id},
        )
        remapped += 1
    db.flush()
    report = reconcile_audit_history(db)
    report.by_entity_action["__remapped_this_run__"] = remapped
    return report


def reconcile_audit_history(db: Session) -> AuditHistoryReconcileReport:
    """Count converged vs legacy_unknown rows; never mutates."""
    rows = db.execute(
        text(
            "SELECT entity_type, action, field, schema_version, created_by, centre_id "
            "FROM audit_log"
        )
    ).all()
    centre_ids = {r[0] for r in db.execute(text("SELECT id FROM centre")).all() if r[0] is not None}
    report = AuditHistoryReconcileReport(total_rows=len(rows))
    key_counts: Counter[str] = Counter()
    unknown_keys: set[str] = set()
    for row in rows:
        key = f"{row.entity_type}:{row.action}"
        key_counts[key] += 1
        if row.created_by is None:
            report.null_actor_rows += 1
        if row.centre_id is not None and row.centre_id not in centre_ids:
            report.orphan_centre_rows += 1
        if int(row.schema_version or 1) >= CONVERGED_SCHEMA_VERSION:
            report.converged_rows += 1
        if row.action in ACTION_CATALOG:
            report.catalog_aligned_rows += 1
        else:
            report.legacy_unknown_rows += 1
            unknown_keys.add(key)
    report.by_entity_action = dict(sorted(key_counts.items()))
    report.legacy_unknown_keys = sorted(unknown_keys)
    return report


def assert_reconcile_invariants(report: AuditHistoryReconcileReport) -> None:
    """Fail closed when counts do not add up."""
    if report.total_rows != report.catalog_aligned_rows + report.legacy_unknown_rows:
        raise AssertionError(
            "audit history reconcile mismatch: "
            f"total={report.total_rows} catalog={report.catalog_aligned_rows} "
            f"legacy_unknown={report.legacy_unknown_rows}"
        )
    if report.converged_rows > report.total_rows:
        raise AssertionError("converged_rows exceeds total_rows")
