#!/usr/bin/env python3
"""Validate source-to-subtree migration evidence against a Git repository."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from migration_common import (
    MigrationError,
    load_json,
    run_git,
    validate_source_manifest,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--commit", help="target revision; defaults to HEAD")
    args = parser.parse_args()

    try:
        repo = args.repo_root.resolve()
        revision = args.commit or run_git(repo, "rev-parse", "HEAD")
        manifest = load_json(args.manifest.resolve())
        validate_source_manifest(manifest, repo, revision)
    except MigrationError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1

    print(f"PASS: migration manifest and target tree verified at {revision}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
