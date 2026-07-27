#!/usr/bin/env python3
"""Restore target main to an approved recovery SHA with explicit confirmation."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from migration_common import MigrationError, load_json, require_sha, run_git


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--authority", type=Path, required=True)
    parser.add_argument("--target", choices=("source", "monorepo"), required=True)
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--remote", default="origin")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args()

    try:
        repo = args.repo_root.resolve()
        authority = load_json(args.authority.resolve())
        rollback = authority.get("rollback")
        if not isinstance(rollback, dict):
            raise MigrationError("authority.rollback object missing")
        target_sha = require_sha(rollback.get(args.target), f"rollback.{args.target}")
        branch = authority.get("target_branch", "main")
        expected = require_sha(rollback.get("expected_remote_sha"), "rollback.expected_remote_sha")
        current = run_git(repo, "ls-remote", args.remote, f"refs/heads/{branch}").split()[0]
        if current != expected:
            raise MigrationError(f"restore lease mismatch: expected {expected}, found {current}")
        run_git(repo, "cat-file", "-e", f"{target_sha}^{{commit}}")
        if not args.apply:
            print(f"DRY-RUN: would restore {args.target} SHA {target_sha} to {args.remote}/{branch}")
            return 0
        if not args.confirm:
            raise MigrationError("--confirm required with --apply")
        run_git(
            repo,
            "push",
            f"--force-with-lease=refs/heads/{branch}:{expected}",
            args.remote,
            f"{target_sha}:refs/heads/{branch}",
        )
    except MigrationError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1

    print("PASS: authority restored")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
