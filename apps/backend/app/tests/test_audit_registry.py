"""Package 0 audit registry structural tests."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from app.services.audit_registry import (
    ACTION_CATALOG,
    AUDIT_ACTION_MAX_LEN,
    COVERAGE_REGISTRY,
    CoverageStatus,
    covered_action_codes,
)

pytestmark = pytest.mark.unit

_BACKEND_ROOT = Path(__file__).resolve().parents[1]
_REPO_CALL_SITES = (
    _BACKEND_ROOT / "api" / "routes",
    _BACKEND_ROOT / "services",
)


def _literal_action_strings(path: Path) -> set[str]:
    """Collect string literals passed as action= in record_* calls."""
    tree = ast.parse(path.read_text())
    found: set[str] = set()

    class Visitor(ast.NodeVisitor):
        def visit_Call(self, node: ast.Call) -> None:
            func = node.func
            name = ""
            if isinstance(func, ast.Attribute):
                name = func.attr
            elif isinstance(func, ast.Name):
                name = func.id
            if name in {
                "record_registered",
                "record_audit",
                "record_event",
                "record_field_changes",
            }:
                for kw in node.keywords:
                    if kw.arg == "action" and isinstance(kw.value, ast.Constant):
                        if isinstance(kw.value.value, str):
                            found.add(kw.value.value)
                # AuditEvent(action="...") nested in record_event
                for arg in node.args:
                    if isinstance(arg, ast.Call):
                        for kw in arg.keywords:
                            if kw.arg == "action" and isinstance(kw.value, ast.Constant):
                                if isinstance(kw.value.value, str):
                                    found.add(kw.value.value)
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
    assert "domain:members" in sites
    assert "domain:attendance" in sites
    assert "domain:documents_protected_reads" in sites
