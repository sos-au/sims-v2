"""Package 0 audit registry structural tests."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from app.services.audit_contract import AuditEventClass
from app.services.audit_registry import (
    ACTION_CATALOG,
    AUDIT_ACTION_MAX_LEN,
    COVERAGE_REGISTRY,
    AuditRetentionClass,
    CoverageStatus,
    covered_action_codes,
)

pytestmark = pytest.mark.unit

_BACKEND_ROOT = Path(__file__).resolve().parents[1]
_REPO_CALL_SITES = (
    _BACKEND_ROOT / "api" / "routes",
    _BACKEND_ROOT / "services",
    _BACKEND_ROOT.parent / "scripts",
)


def _string_constants(node: ast.AST) -> set[str]:
    found: set[str] = set()
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        found.add(node.value)
    elif isinstance(node, ast.IfExp):
        found |= _string_constants(node.body)
        found |= _string_constants(node.orelse)
    return found


def _literal_action_strings(path: Path) -> set[str]:
    """Collect string literals passed as action= kwargs (audit writers/helpers)."""
    tree = ast.parse(path.read_text())
    found: set[str] = set()

    class Visitor(ast.NodeVisitor):
        def visit_Call(self, node: ast.Call) -> None:
            for kw in node.keywords:
                if kw.arg == "action":
                    found.update(_string_constants(kw.value) - {"store_true"})
            self.generic_visit(node)

    Visitor().visit(tree)
    return found


def test_coverage_registry_actions_exist_in_catalog() -> None:
    for entry in COVERAGE_REGISTRY:
        for code in entry.action_codes:
            assert code in ACTION_CATALOG, f"{entry.site} references unknown {code}"
            assert len(code) <= AUDIT_ACTION_MAX_LEN


def test_covered_codes_match_live_call_sites() -> None:
    live: set[str] = set()
    for root in _REPO_CALL_SITES:
        for path in root.rglob("*.py"):
            if path.name.startswith("test_"):
                continue
            if path.name in {"audit_service.py", "audit_contract.py", "audit_registry.py"}:
                continue
            live |= _literal_action_strings(path)
    assert live, "expected at least one audited call site"
    unknown = live - set(ACTION_CATALOG)
    assert live <= frozenset(ACTION_CATALOG), f"unregistered live actions: {unknown}"
    # Every COVERED registry code should appear at a live call site.
    assert covered_action_codes() <= live


def test_deferred_domains_are_inventoried() -> None:
    deferred = [e for e in COVERAGE_REGISTRY if e.status is not CoverageStatus.COVERED]
    sites = {e.site for e in deferred}
    # Plan 09b Package 2 closed this domain (mutations + protected-file authz).
    assert "domain:documents_protected_reads" not in sites
    covered_docs = next(
        e for e in COVERAGE_REGISTRY if e.site == "domain:documents_protected_reads"
    )
    assert covered_docs.status is CoverageStatus.COVERED
    assert "domain:cards_qr_lifecycle" in sites
    assert "domain:reference_seed_only" in sites
    assert "domain:members" not in sites
    assert "domain:attendance" not in sites


def test_core_domain_actions_are_covered() -> None:
    covered = covered_action_codes()
    for code in (
        "sangat.create",
        "sangat.update",
        "sangat.family_assign",
        "sevadar.create",
        "sevadar.register",
        "attendance.record",
        "attendance.checkout",
        "attendance.void",
        "attendance.correct",
        "sangat_attendance.create",
        "sangat_attendance.update",
        "waitlist.create",
        "waitlist.update",
        "waitlist.contact_attempt",
        "rotation.cycle_create",
        "rotation.cycle_start",
        "rotation.cycle_confirm",
        "rotation.cycle_delete",
        "rotation.proposals_generate",
        "seva.create",
        "seva.update",
        "centre.create",
        "seva_area.create",
        "seva_area.update",
        "seva_demand.create",
    ):
        assert code in covered


@pytest.mark.parametrize(
    "code",
    (
        "qr_credential.resolve",
        "qr_credential.preview",
        "qr_credential.check_out",
    ),
)
def test_qr_credential_access_actions_use_security_classification(code: str) -> None:
    spec = ACTION_CATALOG[code]

    assert spec.event_class is AuditEventClass.ACCESS_ACTIVITY
    assert spec.retention_class is AuditRetentionClass.SECURITY_V1


def test_attendance_checkout_remains_domain_change() -> None:
    spec = ACTION_CATALOG["attendance.checkout"]

    assert spec.event_class is AuditEventClass.DOMAIN_CHANGE
