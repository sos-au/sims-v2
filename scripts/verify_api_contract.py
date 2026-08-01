#!/usr/bin/env python3
"""Export and verify the deterministic FastAPI OpenAPI artefact."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "apps" / "backend"
CONTRACT_DIR = ROOT / "packages" / "api-contracts"
OPENAPI_JSON = CONTRACT_DIR / "openapi.json"


def load_openapi() -> dict[str, Any]:
    os.environ.setdefault("APP_ENV", "development")
    os.environ.setdefault("SECRET_KEY", "contract-export-only")
    sys.path.insert(0, str(BACKEND))
    from app.main import app

    return app.openapi()


def serialise_openapi(openapi: dict[str, Any]) -> str:
    return json.dumps(openapi, indent=2, sort_keys=True) + "\n"


def expected_outputs() -> dict[Path, str]:
    openapi = load_openapi()
    return {OPENAPI_JSON: serialise_openapi(openapi)}


def verify(write: bool) -> list[str]:
    issues: list[str] = []
    outputs = expected_outputs()
    if write:
        CONTRACT_DIR.mkdir(parents=True, exist_ok=True)
        for path, content in outputs.items():
            path.write_text(content)
        return issues

    for path, content in outputs.items():
        if not path.exists():
            issues.append(f"missing generated contract: {path.relative_to(ROOT)}")
            continue
        actual = path.read_text()
        if actual != content:
            issues.append(f"stale generated contract: {path.relative_to(ROOT)}")
    return issues


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true", help="rewrite generated contract files")
    args = parser.parse_args()

    issues = verify(write=args.write)
    if issues:
        print("FAIL:")
        print("\n".join(f"- {issue}" for issue in issues))
        return 1
    print("PASS: API contract artefacts are current")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
