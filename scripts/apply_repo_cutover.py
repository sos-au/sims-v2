#!/usr/bin/env python3
"""Apply approved fast-forward monorepo promotion; dry-run by default."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from migration_common import MigrationError, load_json, require_sha, run_git


def remote_head(repo: Path, remote: str, branch: str) -> str:
    output = run_git(repo, "ls-remote", remote, f"refs/heads/{branch}")
    if not output:
        raise MigrationError(f"remote branch not found: {remote}/{branch}")
    return output.split()[0]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--handoff", type=Path, required=True)
    parser.add_argument("--approval", type=Path, required=True)
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--remote", default="origin")
    parser.add_argument("--push", action="store_true")
    args = parser.parse_args()

    try:
        repo = args.repo_root.resolve()
        handoff = load_json(args.handoff.resolve())
        approval = load_json(args.approval.resolve())
        if approval.get("status") != "APPROVED":
            raise MigrationError("cutover approval status is not APPROVED")
        candidate = require_sha(approval.get("candidate_sha"), "approval.candidate_sha")
        branch = approval.get("target_branch", "main")
        if run_git(repo, "rev-parse", "HEAD") != candidate:
            raise MigrationError("working tree HEAD does not equal approved candidate SHA")
        if run_git(repo, "status", "--porcelain"):
            raise MigrationError("working tree is dirty")
        expected = require_sha(approval.get("expected_remote_sha"), "approval.expected_remote_sha")
        current = remote_head(repo, args.remote, branch)
        if current != expected and current != candidate:
            raise MigrationError(f"remote changed: expected {expected}, found {current}")
        if handoff.get("status") not in {"PASS", "APPROVED"}:
            raise MigrationError("handoff status is not PASS/APPROVED")
        handoff_candidate = require_sha(handoff.get("candidate_sha"), "handoff.candidate_sha")
        if handoff_candidate != candidate:
            raise MigrationError("handoff and approval candidate SHAs differ")
        if current == candidate:
            print("PASS: target already at approved candidate; no push needed")
            return 0
        if not args.push:
            print(f"DRY-RUN: would atomically push {candidate} to {args.remote}/{branch}")
            return 0
        run_git(repo, "push", "--atomic", args.remote, f"{candidate}:refs/heads/{branch}")
    except MigrationError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1

    print("PASS: approved candidate promoted")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
