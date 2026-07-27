#!/usr/bin/env python3
"""Validate published Markdown links, statuses and exclusion boundaries."""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from urllib.parse import urlsplit

VALID_STATUSES = {
    "Draft",
    "Review",
    "Accepted",
    "Rejected",
    "Superseded",
    "Approved",
    "Active",
    "Completed",
    "Abandoned",
}
LINK_RE = re.compile(r"\[[^]]+\]\(([^)]+)\)")
STATUS_RE = re.compile(r"^Status:\s*(.+)$", re.MULTILINE)


def validate(root: Path) -> list[str]:
    issues: list[str] = []
    for path in sorted(root.rglob("*.md")):
        relative = path.relative_to(root)
        text = path.read_text()
        for number, line in enumerate(text.splitlines(), start=1):
            if line.rstrip() != line:
                issues.append(f"{relative}:{number}: trailing whitespace")
            lower = line.casefold()
            if "critical-analysis" in lower:
                issues.append(f"{relative}:{number}: private analysis name in published docs")

        is_numbered_record = bool(re.match(r"^\d+-", relative.name))
        if relative.parts[0] in {"decisions", "product-specs"} and is_numbered_record:
            statuses = STATUS_RE.findall(text)
            if not statuses:
                issues.append(f"{relative}: missing Status")
            for status in statuses:
                if status.strip() not in VALID_STATUSES:
                    issues.append(f"{relative}: invalid Status {status.strip()!r}")

        for target in LINK_RE.findall(text):
            target = target.strip().split("#", 1)[0].split("?", 1)[0]
            parsed = urlsplit(target)
            if not target or parsed.scheme or target.startswith("/"):
                continue
            link_path = (path.parent / target).resolve()
            if not link_path.is_file() and not link_path.is_dir():
                issues.append(f"{relative}: broken link {target}")
    return issues


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    issues = validate(args.root.resolve())
    if issues:
        print("FAIL:")
        print("\n".join(f"- {issue}" for issue in issues))
        return 1
    print(f"PASS: documentation validated at {args.root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
