#!/usr/bin/env python3
"""Verify desktop release metadata, files, archive contents and provenance."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import tarfile
import tempfile
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

try:
    from scripts.desktop_common import (
        SEMVER,
        safe_extract_tar,
        safe_extract_zip,
        sha256_file,
    )
except ModuleNotFoundError:
    from desktop_common import SEMVER, safe_extract_tar, safe_extract_zip, sha256_file


def load_manifest(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("manifest must be a JSON object")
    return value


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def safe_artifact_path(root: Path, value: str) -> Path:
    path = (root / value).resolve()
    if root.resolve() != path and root.resolve() not in path.parents:
        raise ValueError(f"artifact path escapes output directory: {value}")
    return path


def verify_archive_metadata(archive: Path, manifest: dict[str, Any]) -> None:
    root_name = manifest["package_root"]
    metadata_name = f"{root_name}/release-metadata.json"
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as source:
            if metadata_name not in source.namelist():
                raise ValueError("package metadata missing from zip archive")
            metadata = json.loads(source.read(metadata_name))
    else:
        with tarfile.open(archive, "r:gz") as source:
            member = source.getmember(metadata_name)
            content = source.extractfile(member)
            if content is None:
                raise ValueError("package metadata is not a regular file")
            metadata = json.loads(content.read())
    expected = {
        "source_sha": manifest["source_sha"],
        "version": manifest["version"],
        "target": manifest["target"]["name"],
    }
    if {key: metadata.get(key) for key in expected} != expected:
        raise ValueError("package metadata does not match release manifest")


def verify_signatures(archive: Path, manifest: dict[str, Any]) -> None:
    paths = manifest["signing"].get("paths", [])
    if not paths or not manifest["signing"].get("signer"):
        raise ValueError("signed manifest must list signer and signed paths")
    with tempfile.TemporaryDirectory(prefix="sims-release-verify-") as temporary:
        root = Path(temporary)
        if archive.suffix == ".zip":
            with zipfile.ZipFile(archive) as source:
                safe_extract_zip(source, root)
        else:
            with tarfile.open(archive, "r:gz") as source:
                safe_extract_tar(source, root)
        package_root = root / manifest["package_root"]
        for relative in paths:
            path = package_root / relative
            if not path.is_file():
                raise ValueError(f"signed package path missing: {relative}")
            if manifest["target"]["os"] == "windows":
                subprocess.run(["signtool", "verify", "/pa", "/all", "/v", str(path)], check=True)
            else:
                subprocess.run(
                    ["codesign", "--verify", "--deep", "--strict", str(path)], check=True
                )


def validate_manifest(
    manifest_path: Path,
    *,
    commit: str | None = None,
    expected_channel: str | None = None,
    allow_expired: bool = False,
) -> dict[str, Any]:
    manifest = load_manifest(manifest_path)
    required = {
        "schema_version",
        "kind",
        "channel",
        "source_sha",
        "version",
        "target",
        "created_at",
        "package_root",
        "signing",
        "artifacts",
    }
    missing = required - manifest.keys()
    if missing:
        raise ValueError(f"manifest missing fields: {sorted(missing)}")
    if manifest["kind"] != "sims-desktop-release" or manifest["schema_version"] != 1:
        raise ValueError("unsupported release manifest")
    if not re.fullmatch(r"[0-9a-f]{40}", manifest["source_sha"]):
        raise ValueError("source_sha must be a full Git commit SHA")
    if not SEMVER.fullmatch(manifest["version"]):
        raise ValueError("version must be SemVer")
    if manifest["channel"] not in {"development", "rc", "stable"}:
        raise ValueError("unsupported release channel")
    if expected_channel and manifest["channel"] != expected_channel:
        raise ValueError(f"expected channel {expected_channel}, got {manifest['channel']}")
    created = parse_time(manifest["created_at"])
    expires = manifest.get("expires_at")
    if manifest["channel"] == "development":
        if not expires or parse_time(expires) - created != timedelta(days=7):
            raise ValueError("development artefact expiry must be exactly seven days")
        if not allow_expired and parse_time(expires) <= datetime.now(UTC):
            raise ValueError("development artefact has expired")
        if manifest.get("label") != "UNSIGNED-TEST":
            raise ValueError("development artefact must be labelled UNSIGNED-TEST")
    elif manifest.get("signing", {}).get("status") != "signed":
        raise ValueError("RC and stable artefacts must be signed")
    elif not manifest.get("signing", {}).get("signer"):
        raise ValueError("signed artefact must identify signer")
    if commit and manifest["source_sha"] != commit:
        raise ValueError("manifest source SHA does not match requested commit")

    root = manifest_path.parent
    artifacts = manifest["artifacts"]
    if not isinstance(artifacts, list) or not artifacts:
        raise ValueError("manifest must list artifacts")
    for artifact in artifacts:
        path = safe_artifact_path(root, artifact["path"])
        if not path.is_file():
            raise ValueError(f"artifact missing: {artifact['path']}")
        if path.stat().st_size != artifact["size"] or sha256_file(path) != artifact["sha256"]:
            raise ValueError(f"artifact checksum mismatch: {artifact['path']}")
    checksum_artifact = next(
        (artifact for artifact in artifacts if artifact["path"].endswith("checksums.sha256")),
        None,
    )
    if checksum_artifact is None:
        raise ValueError("manifest must include checksums.sha256")
    checksum_path = safe_artifact_path(root, checksum_artifact["path"])
    checksums = {
        line.split(maxsplit=1)[1]: line.split(maxsplit=1)[0]
        for line in checksum_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    }
    for artifact in artifacts:
        if artifact["path"] == checksum_artifact["path"]:
            continue
        if checksums.get(artifact["path"]) != artifact["sha256"]:
            raise ValueError(f"checksums file does not bind {artifact['path']}")
    archive = next(
        safe_artifact_path(root, artifact["path"])
        for artifact in artifacts
        if artifact["path"].endswith((".zip", ".tar.gz"))
    )
    verify_archive_metadata(archive, manifest)
    provenance = next(
        safe_artifact_path(root, artifact["path"])
        for artifact in artifacts
        if artifact["path"].endswith(".provenance.json")
    )
    provenance_data = load_manifest(provenance)
    if provenance_data.get("source_sha") != manifest["source_sha"]:
        raise ValueError("provenance source SHA mismatch")
    for artifact_path, digest in provenance_data.get("asset_sha256", {}).items():
        matching = next((item for item in artifacts if item["path"] == artifact_path), None)
        if matching is None or matching["sha256"] != digest:
            raise ValueError(f"provenance asset digest mismatch: {artifact_path}")
    if manifest["channel"] in {"rc", "stable"}:
        if provenance_data.get("workflow") != "Desktop Release":
            raise ValueError("RC/stable provenance must come from Desktop Release workflow")
        verify_signatures(archive, manifest)
    return manifest


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--commit")
    parser.add_argument("--channel", choices=("development", "rc", "stable"))
    parser.add_argument("--allow-expired", action="store_true")
    return parser.parse_args()


if __name__ == "__main__":
    try:
        args = arguments()
        validate_manifest(
            args.manifest.resolve(),
            commit=args.commit,
            expected_channel=args.channel,
            allow_expired=args.allow_expired,
        )
    except (OSError, KeyError, StopIteration, ValueError, json.JSONDecodeError) as error:
        print(f"FAIL: {error}")
        raise SystemExit(1) from error
    print(f"PASS: verified release manifest {args.manifest}")
