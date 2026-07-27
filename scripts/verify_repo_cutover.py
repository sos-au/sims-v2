#!/usr/bin/env python3
"""Verify target authority, source refs and exclusion evidence after promotion."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from migration_common import MigrationError, load_json, require_sha, run_git
from validate_migration_manifest import validate_source_manifest


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--authority", type=Path, required=True)
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--remote", default="origin")
    parser.add_argument("--require-archived", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    try:
        repo = args.repo_root.resolve()
        manifest = load_json(args.manifest.resolve())
        authority = load_json(args.authority.resolve())
        candidate = require_sha(authority.get("candidate_sha"), "authority.candidate_sha")
        branch = authority.get("target_branch", "main")
        remote_head = run_git(repo, "ls-remote", args.remote, f"refs/heads/{branch}").split()[0]
        run_git(repo, "merge-base", "--is-ancestor", candidate, remote_head)
        validate_source_manifest(manifest, repo, candidate)
        source_results = []
        for source in manifest["sources"]:
            source_head = run_git(repo, "ls-remote", source["repository"], "refs/heads/main").split()[0]
            expected_source_sha = source.get("archive_notice_sha", source["source_sha"])
            if source_head != expected_source_sha:
                raise MigrationError(f"source SHA changed: {source['name']}")
            source_results.append(
                {
                    "name": source["name"],
                    "import_sha": source["source_sha"],
                    "sha": source_head,
                }
            )
            if args.require_archived:
                owner_repo = source["repository"].removeprefix("git@github.com:").removesuffix(".git")
                try:
                    result = subprocess.run(
                        ["gh", "api", f"repos/{owner_repo}", "--jq", ".archived"],
                        check=False,
                        capture_output=True,
                        text=True,
                        timeout=120,
                    )
                except subprocess.TimeoutExpired as exc:
                    raise MigrationError(f"archive check timed out: {owner_repo}") from exc
                if result.returncode or result.stdout.strip() != "true":
                    raise MigrationError(f"source repository is not archived: {owner_repo}")
        result = {"status": "PASS", "candidate_sha": candidate, "remote_sha": remote_head, "sources": source_results}
        if args.output:
            args.output.write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps(result, indent=2))
    except (MigrationError, IndexError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
