#!/usr/bin/env python3
"""Fail npm audit JSON when high/critical findings are outside the allowlist.

braces through 3.0.3 has no published fix for GHSA-vfj7-8cjw-p6xm yet; keep it
(and pure transitive parents) allowlisted until a release newer than 3.0.3 lands.
"""

from __future__ import annotations

import json
import sys
from typing import Any

# Advisory IDs that are accepted until an upstream fix is published.
ALLOWED_HIGH: frozenset[str] = frozenset(
    {
        "GHSA-vfj7-8cjw-p6xm",  # braces <=3.0.3 — no npm release yet
    }
)


def _via_entries(via: Any) -> list[Any]:
    return via if isinstance(via, list) else []


def _advisory_ids(entry: dict[str, Any]) -> set[str]:
    ids: set[str] = set()
    for item in _via_entries(entry.get("via")):
        if isinstance(item, dict):
            url = item.get("url")
            if isinstance(url, str) and "GHSA-" in url:
                ids.add(url.rstrip("/").rsplit("/", 1)[-1])
            source = item.get("source")
            if isinstance(source, str) and source.startswith("GHSA-"):
                ids.add(source)
        elif isinstance(item, str) and item.startswith("GHSA-"):
            ids.add(item)
    return ids


def _via_packages(entry: dict[str, Any]) -> set[str]:
    pkgs: set[str] = set()
    for item in _via_entries(entry.get("via")):
        if isinstance(item, str) and not item.startswith("GHSA-"):
            pkgs.add(item)
        elif isinstance(item, dict):
            name = item.get("name") or item.get("dependency")
            if isinstance(name, str):
                pkgs.add(name)
    return pkgs


def _is_allowlisted(name: str, vulns: dict[str, Any], memo: dict[str, bool]) -> bool:
    if name in memo:
        return memo[name]
    entry = vulns.get(name)
    if not isinstance(entry, dict):
        memo[name] = False
        return False

    ids = _advisory_ids(entry)
    if ids:
        ok = bool(ids) and ids.issubset(ALLOWED_HIGH)
        memo[name] = ok
        return ok

    pkgs = _via_packages(entry)
    if not pkgs:
        # Direct braces finding may use numeric source ids; treat by name.
        ok = name == "braces" and "GHSA-vfj7-8cjw-p6xm" in ALLOWED_HIGH
        memo[name] = ok
        return ok

    # Pure transitive parent of allowlisted findings.
    memo[name] = False  # cycle guard
    ok = all(_is_allowlisted(pkg, vulns, memo) for pkg in pkgs)
    memo[name] = ok
    return ok


def main() -> int:
    report = json.load(sys.stdin)
    vulns = report.get("vulnerabilities") or {}
    memo: dict[str, bool] = {}
    blockers: list[str] = []
    for name, entry in sorted(vulns.items()):
        if not isinstance(entry, dict):
            continue
        severity = str(entry.get("severity") or "").lower()
        if severity not in {"high", "critical"}:
            continue
        if _is_allowlisted(name, vulns, memo):
            continue
        ids = _advisory_ids(entry)
        label = ", ".join(sorted(ids)) if ids else "transitive"
        blockers.append(f"{name} ({severity}): {label}")

    if blockers:
        print("FAIL: npm audit high/critical findings outside allowlist:")
        for row in blockers:
            print(f"- {row}")
        return 1

    print("PASS: npm audit high/critical findings are empty or allowlisted")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
