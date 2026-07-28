#!/usr/bin/env python3
"""Create a read-only Plan 18 testing baseline inventory."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import tomllib
from pathlib import Path
from typing import Any


ROUTER_PREFIX_RE = re.compile(
    r"^(?P<name>[a-zA-Z_][a-zA-Z0-9_]*)\s*=\s*APIRouter\((?P<args>[^)]*)\)",
    re.MULTILINE,
)
PREFIX_RE = re.compile(r"prefix\s*=\s*[\"']([^\"']*)[\"']")
ROUTE_RE = re.compile(
    r"@(?P<router>[a-zA-Z_][a-zA-Z0-9_]*)\.(?P<method>get|post|put|patch|delete)"
    r"\(\s*[\"'](?P<path>[^\"']*)[\"']",
)
APP_ROUTE_RE = re.compile(r"@app\.(?P<method>get|post|put|patch|delete)\(\s*[\"'](?P<path>[^\"']*)[\"']")
TEST_DEF_RE = re.compile(r"^def test_", re.MULTILINE)
MARK_RE = re.compile(r"@pytest\.mark\.([a-zA-Z_][a-zA-Z0-9_]*)")
STATUS_RE = re.compile(r"^Status:\s*(.+)$", re.MULTILINE)


def rel(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def git_sha(root: Path) -> str:
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    return json.loads(path.read_text())


def join_paths(*parts: str) -> str:
    combined = "/".join(part.strip("/") for part in parts if part and part != "/")
    return f"/{combined}" if combined else "/"


def backend_inventory(root: Path) -> dict[str, Any]:
    backend = root / "apps" / "backend"
    pyproject = backend / "pyproject.toml"
    config = tomllib.loads(pyproject.read_text()) if pyproject.exists() else {}
    pytest_config = config.get("tool", {}).get("pytest", {}).get("ini_options", {})

    test_files = sorted((backend / "app" / "tests").glob("test_*.py"))
    test_functions = 0
    markers: dict[str, int] = {}
    create_all_files: list[str] = []
    auth_override_files: list[str] = []
    for path in test_files + [backend / "app" / "tests" / "conftest.py"]:
        if not path.exists():
            continue
        text = path.read_text()
        test_functions += len(TEST_DEF_RE.findall(text))
        for marker in MARK_RE.findall(text):
            markers[marker] = markers.get(marker, 0) + 1
        if "SQLModel.metadata.create_all" in text:
            create_all_files.append(rel(path, root))
        if "dependency_overrides" in text and "_get_current_user" in text:
            auth_override_files.append(rel(path, root))

    api_prefix = "/api/v1"
    routes = []
    for path in sorted((backend / "app" / "api" / "routes").glob("*.py")):
        text = path.read_text()
        router_prefixes: dict[str, str] = {}
        for match in ROUTER_PREFIX_RE.finditer(text):
            prefix_match = PREFIX_RE.search(match.group("args"))
            router_prefixes[match.group("name")] = prefix_match.group(1) if prefix_match else ""
        for match in ROUTE_RE.finditer(text):
            router_name = match.group("router")
            route_path = match.group("path")
            routes.append(
                {
                    "method": match.group("method").upper(),
                    "path": join_paths(api_prefix, router_prefixes.get(router_name, ""), route_path),
                    "router": router_name,
                    "file": rel(path, root),
                }
            )

    main_py = backend / "app" / "main.py"
    if main_py.exists():
        for match in APP_ROUTE_RE.finditer(main_py.read_text()):
            routes.append(
                {
                    "method": match.group("method").upper(),
                    "path": match.group("path"),
                    "router": "app",
                    "file": rel(main_py, root),
                }
            )

    migrations = sorted((backend / "app" / "alembic" / "versions").glob("*.py"))
    return {
        "pytest_config": pytest_config,
        "test_files": [rel(path, root) for path in test_files],
        "test_file_count": len(test_files),
        "test_function_count": test_functions,
        "markers_seen": dict(sorted(markers.items())),
        "create_all_files": create_all_files,
        "auth_override_files": sorted(set(auth_override_files)),
        "route_count": len(routes),
        "routes": routes,
        "migration_count": len(migrations),
    }


def frontend_inventory(root: Path) -> dict[str, Any]:
    frontend = root / "apps" / "frontend"
    package = read_json(frontend / "package.json")
    test_files = sorted(frontend.glob("src/**/*.test.*"))
    api_clients = sorted(frontend.glob("src/lib/*-api.ts"))
    app_routes = sorted(frontend.glob("src/app/**/page.tsx"))
    return {
        "scripts": package.get("scripts", {}),
        "dependencies": sorted(package.get("dependencies", {}).keys()),
        "dev_dependencies": sorted(package.get("devDependencies", {}).keys()),
        "test_files": [rel(path, root) for path in test_files],
        "test_file_count": len(test_files),
        "api_client_files": [rel(path, root) for path in api_clients],
        "app_route_files": [rel(path, root) for path in app_routes],
    }


def docs_inventory(root: Path) -> dict[str, Any]:
    statuses: dict[str, list[str]] = {}
    for path in sorted((root / "docs").rglob("*.md")):
        found = STATUS_RE.findall(path.read_text())
        if found:
            statuses[rel(path, root)] = [item.strip() for item in found]
    return {"status_records": statuses, "status_record_count": len(statuses)}


def workflow_inventory(root: Path) -> dict[str, Any]:
    workflows = sorted((root / ".github" / "workflows").glob("*.yml"))
    workflows.extend(sorted((root / ".github" / "workflows").glob("*.yaml")))
    return {
        "workflow_files": [rel(path, root) for path in workflows],
        "workflow_file_count": len(workflows),
    }


def gap_summary(inventory: dict[str, Any]) -> list[str]:
    gaps: list[str] = []
    backend = inventory["backend"]
    frontend = inventory["frontend"]
    workflows = inventory["workflows"]

    pytest_config = backend.get("pytest_config", {})
    if not pytest_config.get("markers"):
        gaps.append("backend pytest markers are not declared")
    if "--strict-markers" not in str(pytest_config.get("addopts", "")):
        gaps.append("backend pytest strict markers are not enabled")
    if backend.get("create_all_files"):
        gaps.append("backend tests still use SQLModel.metadata.create_all")
    if not frontend.get("test_files"):
        gaps.append("frontend has no test files")
    if "test:component" not in frontend.get("scripts", {}):
        gaps.append("frontend has no component test command")
    if workflows.get("workflow_file_count", 0) == 0:
        gaps.append("repository checkout has no tracked GitHub workflow files")
    return gaps


def build_inventory(root: Path) -> dict[str, Any]:
    inventory = {
        "schema_version": 1,
        "inventory_target_sha": git_sha(root),
        "backend": backend_inventory(root),
        "frontend": frontend_inventory(root),
        "docs": docs_inventory(root),
        "workflows": workflow_inventory(root),
    }
    inventory["known_gaps"] = gap_summary(inventory)
    return inventory


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--output", type=Path)
    parser.add_argument("--fail-on-gaps", action="store_true")
    args = parser.parse_args()

    root = args.root.resolve()
    inventory = build_inventory(root)
    payload = json.dumps(inventory, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload)
    else:
        print(payload, end="")

    if args.fail_on_gaps and inventory["known_gaps"]:
        for gap in inventory["known_gaps"]:
            print(f"GAP: {gap}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
