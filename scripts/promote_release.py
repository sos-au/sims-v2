#!/usr/bin/env python3
"""Promote signed RC metadata without rebuilding or changing package bytes."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path

try:
    from scripts.desktop_common import SEMVER, sha256_file, write_json
    from scripts.verify_release_manifest import validate_manifest
except ModuleNotFoundError:
    from desktop_common import SEMVER, sha256_file, write_json
    from verify_release_manifest import validate_manifest


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rc-manifest", type=Path, required=True)
    parser.add_argument("--stable-version", required=True)
    parser.add_argument("--approval", type=Path, required=True)
    parser.add_argument("--approval-signature", type=Path, required=True)
    parser.add_argument("--approval-public-key", type=Path, required=True)
    parser.add_argument("--signature-run-id")
    parser.add_argument("--output", type=Path, required=True)
    return parser.parse_args()


def promote(args: argparse.Namespace) -> Path:
    if not SEMVER.fullmatch(args.stable_version):
        raise ValueError("stable version must be SemVer")
    rc_path = args.rc_manifest.resolve()
    rc = validate_manifest(
        rc_path,
        expected_channel="rc",
        preverified_signature_run_id=args.signature_run_id,
    )
    if rc["version"] != args.stable_version:
        raise ValueError("stable version must match embedded RC version")
    approval = json.loads(args.approval.read_text(encoding="utf-8"))
    if approval.get("approved") is not True:
        raise ValueError("go/no-go approval is not true")
    if approval.get("source_sha") != rc["source_sha"]:
        raise ValueError("approval source SHA does not match RC")
    target = rc["target"]["name"]
    approved_hashes = approval.get("rc_manifest_sha256")
    if isinstance(approved_hashes, dict):
        if approved_hashes.get(target) != sha256_file(rc_path):
            raise ValueError("approval does not bind the exact target RC manifest")
    elif approved_hashes != sha256_file(rc_path):
        raise ValueError("approval does not bind the exact RC manifest")
    approvers = {
        value.strip()
        for value in os.getenv("SIMS_RELEASE_APPROVERS", "").split(",")
        if value.strip()
    }
    if not approval.get("signer") or approval["signer"] not in approvers:
        raise ValueError("approval signer is not allowlisted")
    expected_key_digest = (
        os.getenv("SIMS_RELEASE_APPROVAL_KEY_SHA256", "").strip().lower()
    )
    if not expected_key_digest:
        raise ValueError("trusted approval public-key digest is not configured")
    if sha256_file(args.approval_public_key) != expected_key_digest:
        raise ValueError(
            "approval public key does not match trusted release configuration"
        )
    subprocess.run(
        [
            "cosign",
            "verify-blob",
            "--key",
            str(args.approval_public_key.resolve()),
            "--signature",
            str(args.approval_signature.resolve()),
            str(args.approval.resolve()),
        ],
        check=True,
    )
    args.output.mkdir(parents=True, exist_ok=True)
    promotion = args.output / "stable-promotion.json"
    write_json(
        promotion,
        {
            "schema_version": 1,
            "kind": "sims-desktop-stable-promotion",
            "version": args.stable_version,
            "source_sha": rc["source_sha"],
            "rc_manifest_sha256": sha256_file(rc_path),
            "artifacts": rc["artifacts"],
            "approval": approval,
            "rebuild": False,
        },
    )
    return promotion


if __name__ == "__main__":
    try:
        result = promote(arguments())
    except (OSError, KeyError, ValueError, json.JSONDecodeError) as error:
        print(f"FAIL: {error}")
        raise SystemExit(1) from error
    print(f"PASS: promoted stable metadata {result}")
