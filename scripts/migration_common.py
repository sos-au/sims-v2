"""Shared, fail-closed helpers for monorepo migration commands."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

SHA_RE = re.compile(r"^[0-9a-f]{40}$")
FORBIDDEN_SUFFIXES = (
    ".db",
    ".db-shm",
    ".db-wal",
    ".db-journal",
    ".sqlite",
    ".sqlite-shm",
    ".sqlite-wal",
    ".sqlite-journal",
    ".sqlite3",
    ".sqlite3-shm",
    ".sqlite3-wal",
    ".sqlite3-journal",
)


class MigrationError(RuntimeError):
    """Raised when migration evidence cannot be verified."""


def run_git(repo: Path, *args: str) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(repo), *args],
            check=False,
            capture_output=True,
            text=True,
            timeout=120,
        )
    except subprocess.TimeoutExpired as exc:
        raise MigrationError(f"git {' '.join(args)} timed out") from exc
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip()
        raise MigrationError(f"git {' '.join(args)} failed: {detail}")
    return result.stdout.strip()


def load_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise MigrationError(f"cannot read JSON manifest {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise MigrationError(f"manifest root must be object: {path}")
    return value


def require_sha(value: Any, label: str) -> str:
    if not isinstance(value, str) or not SHA_RE.fullmatch(value):
        raise MigrationError(f"{label} must be full 40-character SHA-1")
    return value


def require_relative_prefix(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value or value.startswith("/"):
        raise MigrationError(f"{label} must be relative and non-empty")
    path = Path(value)
    if ".." in path.parts or "." in path.parts:
        raise MigrationError(f"{label} contains unsafe path components")
    return value.rstrip("/")


def commit_exists(repo: Path, sha: str) -> None:
    run_git(repo, "rev-parse", "--verify", f"{sha}^{{commit}}")


def tree_for(repo: Path, revision: str) -> str:
    return run_git(repo, "rev-parse", "--verify", f"{revision}^{{tree}}")


def tree_at_prefix(repo: Path, revision: str, prefix: str) -> str:
    return run_git(repo, "rev-parse", "--verify", f"{revision}:{prefix}")


def tree_paths(repo: Path, revision: str) -> list[str]:
    output = run_git(repo, "ls-tree", "-r", "--full-tree", "--name-only", revision)
    return [line for line in output.splitlines() if line]


def validate_target_tree(repo: Path, revision: str) -> list[str]:
    issues: list[str] = []
    raw = run_git(repo, "ls-tree", "-r", "--full-tree", revision)
    paths = []
    for line in raw.splitlines():
        mode, _, path = line.partition("\t")
        if mode.startswith("160000"):
            issues.append(f"gitlink present: {path}")
        if mode.startswith("120000"):
            target = run_git(repo, "show", f"{revision}:{path}")
            if target.startswith("/") or ".." in Path(target).parts:
                issues.append(f"symlink escapes source tree: {path} -> {target}")
            else:
                target_path = (Path(path).parent / target).as_posix()
                try:
                    run_git(repo, "cat-file", "-e", f"{revision}:{target_path}")
                except MigrationError:
                    issues.append(f"invalid symlink: {path} -> {target}")
        paths.append(path)

    folded: dict[str, str] = {}
    for path in paths:
        folded_path = path.casefold()
        previous = folded.get(folded_path)
        if previous and previous != path:
            issues.append(f"case-folding collision: {previous} / {path}")
        folded[folded_path] = path

        lower = path.casefold()
        if lower == ".ds_store" or "/.ds_store" in lower:
            issues.append(f"excluded OS file present: {path}")
        if lower == "critical-analysis" or lower.startswith("critical-analysis/"):
            issues.append(f"private analysis path present: {path}")
        if any(lower.endswith(suffix) for suffix in FORBIDDEN_SUFFIXES):
            issues.append(f"database artefact present: {path}")
        if "/.git/" in lower or lower.startswith(".git/") or lower.endswith("/.git"):
            issues.append(f"nested Git metadata present: {path}")
    return issues


def validate_source_manifest(manifest: dict[str, Any], repo: Path, revision: str) -> None:
    target = manifest.get("target")
    if not isinstance(target, dict):
        raise MigrationError("manifest target object missing")
    sources = manifest.get("sources")
    if not isinstance(sources, list) or not sources:
        raise MigrationError("manifest sources must be non-empty list")

    seen_names: set[str] = set()
    seen_prefixes: set[str] = set()
    for index, source in enumerate(sources):
        if not isinstance(source, dict):
            raise MigrationError(f"sources[{index}] must be object")
        name = source.get("name")
        if not isinstance(name, str) or not name or name in seen_names:
            raise MigrationError(f"duplicate/invalid source name at sources[{index}]")
        seen_names.add(name)
        prefix = require_relative_prefix(source.get("prefix"), f"{name}.prefix")
        if prefix in seen_prefixes:
            raise MigrationError(f"duplicate target prefix: {prefix}")
        seen_prefixes.add(prefix)

        import_sha = require_sha(source.get("import_sha"), f"{name}.import_sha")
        subtree_commit = require_sha(source.get("subtree_commit"), f"{name}.subtree_commit")
        commit_exists(repo, import_sha)
        commit_exists(repo, subtree_commit)
        if tree_for(repo, import_sha) != tree_at_prefix(repo, subtree_commit, prefix):
            raise MigrationError(f"{name}: imported tree differs from subtree prefix")
        require_sha(source.get("source_sha"), f"{name}.source_sha")
        archive_notice_sha = source.get("archive_notice_sha")
        if archive_notice_sha is not None:
            require_sha(archive_notice_sha, f"{name}.archive_notice_sha")
        filtered_sha = source.get("filtered_sha")
        if filtered_sha is not None:
            require_sha(filtered_sha, f"{name}.filtered_sha")

    issues = validate_target_tree(repo, revision)
    if issues:
        raise MigrationError("target tree failed exclusion checks:\n- " + "\n- ".join(issues))

    exclusions = manifest.get("global_exclusions", [])
    if not isinstance(exclusions, list):
        raise MigrationError("global_exclusions must be list")
    exclusion_text = " ".join(str(item).casefold() for item in exclusions)
    for required in (".ds_store", "database", "private"):
        if required not in exclusion_text:
            raise MigrationError(f"global_exclusions missing {required} policy")
