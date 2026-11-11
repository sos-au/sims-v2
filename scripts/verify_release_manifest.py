#!/usr/bin/env python3
"""Verify desktop release metadata, files, archive contents and provenance."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tarfile
import tempfile
import unicodedata
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any

try:
    from scripts.desktop_common import (
        MAX_PACKAGE_BYTES,
        MAX_PACKAGE_FILES,
        SEMVER,
        TARGETS,
        package_name,
        safe_extract_tar,
        safe_extract_zip,
        sha256_file,
    )
except ModuleNotFoundError:
    from desktop_common import (
        MAX_PACKAGE_BYTES,
        MAX_PACKAGE_FILES,
        SEMVER,
        TARGETS,
        package_name,
        safe_extract_tar,
        safe_extract_zip,
        sha256_file,
    )


def load_manifest(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("manifest must be a JSON object")
    return value


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def safe_artifact_path(root: Path, value: str) -> Path:
    if not isinstance(value, str) or "\\" in value:
        raise ValueError(f"invalid artifact path: {value}")
    path = (root / value).resolve()
    if root.resolve() != path and root.resolve() not in path.parents:
        raise ValueError(f"artifact path escapes output directory: {value}")
    return path


def validate_archive_name(name: str, root_name: str) -> str:
    normalised = name.replace("\\", "/").rstrip("/")
    path = PurePosixPath(normalised)
    prefix = f"{root_name}/"
    if (
        not normalised
        or normalised != name.rstrip("/")
        or str(path) != normalised
        or path.is_absolute()
        or ".." in path.parts
        or any(part.rstrip(" .") != part for part in path.parts)
        or (normalised != root_name and not normalised.startswith(prefix))
    ):
        raise ValueError(f"unsafe archive member path: {name}")
    return normalised


def archive_collision_key(name: str) -> str:
    return unicodedata.normalize("NFKC", name).casefold()


def reject_file_prefixes(file_names: list[str], all_names: list[str]) -> None:
    files = {archive_collision_key(name): name for name in file_names}
    for member_name in all_names:
        parts = member_name.split("/")
        for index in range(1, len(parts)):
            parent = "/".join(parts[:index])
            parent_key = archive_collision_key(parent)
            if parent_key in files:
                raise ValueError(
                    f"archive file path is a parent of another member: {files[parent_key]}"
                )


def executable_paths(root_name: str, manifest: dict[str, Any]) -> set[str]:
    if manifest["target"]["os"] == "windows":
        return set()
    return {
        f"{root_name}/backend/sims-backend",
        f"{root_name}/node/bin/node",
        f"{root_name}/start-sims.command",
        f"{root_name}/stop-sims.command",
    }


def verify_archive_metadata(archive: Path, manifest: dict[str, Any]) -> None:
    root_name = manifest["package_root"]
    if (
        not isinstance(root_name, str)
        or not root_name
        or "/" in root_name
        or "\\" in root_name
        or root_name.rstrip(" .") != root_name
        or unicodedata.normalize("NFKC", root_name) != root_name
    ):
        raise ValueError("package_root must be a single safe directory name")
    if archive.stat().st_size > MAX_PACKAGE_BYTES:
        raise ValueError("archive exceeds bounded verification limits")
    metadata_name = f"{root_name}/release-metadata.json"
    required_executables = executable_paths(root_name, manifest)
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as source:
            members = source.filelist
            if len(members) > MAX_PACKAGE_FILES:
                raise ValueError("archive contains too many members")
            names = []
            all_names = []
            expanded_size = 0
            for member in members:
                validated_name = validate_archive_name(member.filename, root_name)
                all_names.append(validated_name)
                file_type = (member.external_attr >> 16) & 0o170000
                file_mode = (member.external_attr >> 16) & 0o0777
                if file_type == 0o120000:
                    raise ValueError("archive contains a symbolic link")
                if member.is_dir():
                    continue
                if validated_name in required_executables and not file_mode & 0o0111:
                    raise ValueError(
                        f"archive executable is not marked executable: {validated_name}"
                    )
                names.append(validated_name)
                expanded_size += member.file_size
                if expanded_size > MAX_PACKAGE_BYTES:
                    raise ValueError(
                        "archive expands beyond bounded verification limits"
                    )
            bad_member = source.testzip()
            if bad_member is not None:
                raise ValueError(f"archive member failed CRC validation: {bad_member}")
            if len(all_names) != len(
                {archive_collision_key(name) for name in all_names}
            ):
                raise ValueError("archive contains duplicate file paths")
            reject_file_prefixes(names, all_names)
            if metadata_name not in names:
                raise ValueError("package metadata missing from zip archive")
            metadata_member = source.getinfo(metadata_name)
            if metadata_member.file_size > 1024 * 1024:
                raise ValueError("package metadata exceeds bounded verification limits")
            metadata = json.loads(source.read(metadata_member))
    else:
        with tarfile.open(archive, "r:gz") as source:
            names = []
            all_names = []
            metadata_member = None
            expanded_size = 0
            for member in source:
                validated_name = validate_archive_name(member.name, root_name)
                all_names.append(validated_name)
                if len(all_names) > MAX_PACKAGE_FILES:
                    raise ValueError("archive contains too many members")
                if member.isdir():
                    continue
                if not member.isfile():
                    raise ValueError("archive contains a non-regular file")
                if validated_name in required_executables and not member.mode & 0o0111:
                    raise ValueError(
                        f"archive executable is not marked executable: {validated_name}"
                    )
                if expanded_size + member.size > MAX_PACKAGE_BYTES:
                    raise ValueError(
                        "archive expands beyond bounded verification limits"
                    )
                content = source.extractfile(member)
                if content is None:
                    raise ValueError("archive member could not be read")
                while content.read(1024 * 1024):
                    pass
                names.append(validated_name)
                expanded_size += member.size
                if validated_name == metadata_name:
                    metadata_member = member
            if len(all_names) != len(
                {archive_collision_key(name) for name in all_names}
            ):
                raise ValueError("archive contains duplicate file paths")
            reject_file_prefixes(names, all_names)
            if metadata_member is None:
                raise ValueError("package metadata missing from tar archive")
            member = metadata_member
            if member.size > 1024 * 1024:
                raise ValueError("package metadata exceeds bounded verification limits")
            content = source.extractfile(member)
            if content is None:
                raise ValueError("package metadata is not a regular file")
            metadata = json.loads(content.read())
    if not isinstance(metadata, dict):
        raise ValueError("package metadata must be a JSON object")
    expected = {
        "schema_version": manifest["schema_version"],
        "application": "SIMS",
        "source_sha": manifest["source_sha"],
        "version": manifest["version"],
        "target": manifest["target"]["name"],
        "channel": manifest["channel"],
        "label": manifest.get("label"),
    }
    if {key: metadata.get(key) for key in expected} != expected:
        raise ValueError("package metadata does not match release manifest")
    verify_package_layout(names, all_names, root_name, manifest, metadata)


def verify_package_layout(
    file_names: list[str],
    all_names: list[str],
    root_name: str,
    manifest: dict[str, Any],
    metadata: dict[str, Any],
) -> None:
    """Reject temporary files and incomplete application package roots."""
    include_docs = metadata.get("include_docs")
    if not isinstance(include_docs, bool):
        raise ValueError("package metadata must declare include_docs")
    if manifest["channel"] != "development" and not include_docs:
        raise ValueError("release packages must include operator documentation")
    target = manifest["target"]
    start_name = "start-sims.cmd" if target["os"] == "windows" else "start-sims.command"
    stop_name = "stop-sims.cmd" if target["os"] == "windows" else "stop-sims.command"
    executable = "sims-backend.exe" if target["os"] == "windows" else "sims-backend"
    expected = {
        "backend",
        "frontend",
        "kiosk",
        "node",
        "Readme.txt",
        start_name,
        stop_name,
        "release-metadata.json",
    }
    if include_docs:
        expected.add("docs")
    prefix = f"{root_name}/"
    outside = [
        name for name in all_names if name != root_name and not name.startswith(prefix)
    ]
    if outside:
        raise ValueError(f"archive contains files outside package root: {outside[:3]}")
    top_level = {
        name.removeprefix(prefix).split("/", 1)[0]
        for name in all_names
        if name.startswith(prefix) and name != prefix
    }
    if top_level != expected:
        raise ValueError(
            "package root contains unexpected entries: "
            f"unexpected={sorted(top_level - expected)}, missing={sorted(expected - top_level)}"
        )
    required = {
        f"{root_name}/backend/{executable}",
        f"{root_name}/frontend/server.js",
        f"{root_name}/frontend/log-wrapper.js",
        f"{root_name}/kiosk/config.py",
        f"{root_name}/kiosk/scanner.py",
        f"{root_name}/Readme.txt",
        f"{root_name}/node/"
        + ("node.exe" if target["os"] == "windows" else "bin/node"),
        f"{root_name}/{start_name}",
        f"{root_name}/{stop_name}",
    }
    if include_docs:
        required.add(f"{root_name}/docs/UPGRADE.md")
    if not required <= set(file_names):
        raise ValueError(
            f"package root is missing files: {sorted(required - set(file_names))}"
        )


def verify_signatures(
    archive: Path, manifest: dict[str, Any], *, verify: bool = True
) -> None:
    paths = manifest["signing"].get("paths", [])
    if (
        not isinstance(paths, list)
        or not paths
        or not all(isinstance(path, str) for path in paths)
        or not manifest["signing"].get("signer")
    ):
        raise ValueError("signed manifest must list signer and signed paths")
    expected_paths = (
        {"backend/sims-backend.exe", "node/node.exe"}
        if manifest["target"]["os"] == "windows"
        else {"backend/sims-backend", "node/bin/node"}
    )
    if set(paths) != expected_paths:
        raise ValueError(
            "signed manifest must list exactly all embedded executable paths"
        )
    with tempfile.TemporaryDirectory(prefix="sims-release-verify-") as temporary:
        root = Path(temporary)
        if archive.suffix == ".zip":
            with zipfile.ZipFile(archive) as source:
                safe_extract_zip(source, root)
        else:
            with tarfile.open(archive, "r:gz") as source:
                safe_extract_tar(source, root)
        package_root = (root / manifest["package_root"]).resolve()
        if root.resolve() not in package_root.parents:
            raise ValueError("signed package root escapes extraction directory")
        for relative in paths:
            path = (package_root / relative).resolve()
            if package_root.resolve() not in path.parents:
                raise ValueError(
                    f"signed package path escapes package root: {relative}"
                )
            if not path.is_file():
                raise ValueError(f"signed package path missing: {relative}")
            if not verify:
                continue
            if manifest["target"]["os"] == "windows":
                subprocess.run(
                    ["signtool", "verify", "/pa", "/all", "/v", str(path)], check=True
                )
            else:
                subprocess.run(
                    ["codesign", "--verify", "--deep", "--strict", str(path)],
                    check=True,
                )


def validate_signature_evidence(
    manifest: dict[str, Any],
    provenance: dict[str, Any],
    archive_sha256: str,
    run_id: str,
) -> None:
    if not re.fullmatch(r"[0-9]+", run_id):
        raise ValueError("signature verification run ID must be numeric")
    evidence = provenance.get("signature_verification")
    if not isinstance(evidence, dict):
        raise ValueError("provenance is missing native signature verification evidence")
    if (
        evidence.get("status") != "verified"
        or evidence.get("run_id") != run_id
        or evidence.get("source_sha") != manifest["source_sha"]
        or evidence.get("target") != manifest["target"]["name"]
        or evidence.get("archive_sha256") != archive_sha256
        or evidence.get("paths") != manifest["signing"].get("paths")
    ):
        raise ValueError(
            "native signature verification evidence does not match release"
        )


def validate_manifest(
    manifest_path: Path,
    *,
    commit: str | None = None,
    expected_channel: str | None = None,
    allow_expired: bool = False,
    preverified_signature_run_id: str | None = None,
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
        raise ValueError(
            f"expected channel {expected_channel}, got {manifest['channel']}"
        )
    created = parse_time(manifest["created_at"])
    expires = manifest.get("expires_at")
    if manifest["channel"] == "development":
        if not expires or parse_time(expires) - created != timedelta(days=1):
            raise ValueError("development artefact expiry must be exactly one day")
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
    target = manifest["target"]
    target_name = target.get("name") if isinstance(target, dict) else None
    canonical_target = (
        TARGETS.get(target_name) if isinstance(target_name, str) else None
    )
    if canonical_target is None or target != {"name": target_name, **canonical_target}:
        raise ValueError("manifest target does not match canonical target metadata")
    expected_root = package_name(manifest["version"], target_name, manifest["channel"])
    if manifest["package_root"] != expected_root:
        raise ValueError("manifest package root does not match release identity")
    if not isinstance(artifacts, list) or not artifacts:
        raise ValueError("manifest must list artifacts")
    for artifact in artifacts:
        if (
            not isinstance(artifact, dict)
            or not {"path", "sha256", "size"} <= artifact.keys()
        ):
            raise ValueError("manifest contains an invalid artifact record")
        path = safe_artifact_path(root, artifact["path"])
        if not path.is_file():
            raise ValueError(f"artifact missing: {artifact['path']}")
        if (
            path.stat().st_size != artifact["size"]
            or sha256_file(path) != artifact["sha256"]
        ):
            raise ValueError(f"artifact checksum mismatch: {artifact['path']}")
    checksum_artifact = next(
        (
            artifact
            for artifact in artifacts
            if artifact["path"].endswith("checksums.sha256")
        ),
        None,
    )
    if checksum_artifact is None:
        raise ValueError("manifest must include checksums.sha256")
    checksum_path = safe_artifact_path(root, checksum_artifact["path"])
    checksums = {}
    for line in checksum_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        fields = line.split(maxsplit=1)
        if len(fields) != 2:
            raise ValueError("checksums file contains an invalid line")
        checksums[fields[1]] = fields[0]
    for artifact in artifacts:
        if artifact["path"] == checksum_artifact["path"]:
            continue
        if checksums.get(artifact["path"]) != artifact["sha256"]:
            raise ValueError(f"checksums file does not bind {artifact['path']}")
    archive_artifacts = [
        artifact
        for artifact in artifacts
        if artifact["path"].endswith((".zip", ".tar.gz"))
    ]
    if len(archive_artifacts) != 1:
        raise ValueError("manifest must contain exactly one package archive")
    archive = safe_artifact_path(root, archive_artifacts[0]["path"])
    archive_sha256 = archive_artifacts[0]["sha256"]
    verify_archive_metadata(archive, manifest)
    sbom_artifact = next(
        artifact
        for artifact in artifacts
        if artifact["path"].endswith(".sbom.cdx.json")
    )
    sbom = load_manifest(safe_artifact_path(root, sbom_artifact["path"]))
    properties = {
        item.get("name"): item.get("value")
        for item in sbom.get("properties", [])
        if isinstance(item, dict)
    }
    component = sbom.get("metadata", {}).get("component", {})
    if (
        properties.get("package_sha256") != archive_sha256
        or properties.get("target") != manifest["target"]["name"]
        or component.get("version") != manifest["version"]
    ):
        raise ValueError("SBOM metadata does not match release manifest")
    provenance = next(
        safe_artifact_path(root, artifact["path"])
        for artifact in artifacts
        if artifact["path"].endswith(".provenance.json")
    )
    provenance_data = load_manifest(provenance)
    if provenance_data.get("source_sha") != manifest["source_sha"]:
        raise ValueError("provenance source SHA mismatch")
    expected_subjects = {
        artifact["path"]
        for artifact in artifacts
        if artifact["path"].endswith((".zip", ".tar.gz", ".sbom.cdx.json"))
    }
    subjects = provenance_data.get("asset_sha256")
    if not isinstance(subjects, dict) or set(subjects) != expected_subjects:
        raise ValueError(
            "provenance subjects must cover package and SBOM artifacts exactly"
        )
    for artifact_path, digest in subjects.items():
        matching = next(
            (item for item in artifacts if item["path"] == artifact_path), None
        )
        if matching is None or matching["sha256"] != digest:
            raise ValueError(f"provenance asset digest mismatch: {artifact_path}")
    if manifest["channel"] in {"rc", "stable"}:
        repository = provenance_data.get("repository")
        workflow_ref = provenance_data.get("workflow_ref")
        expected_workflow = f"{repository}/.github/workflows/desktop-release.yml@"
        if (
            repository != "sos-au/sims-v2"
            or not isinstance(workflow_ref, str)
            or not workflow_ref.startswith(expected_workflow)
            or provenance_data.get("workflow") != "Desktop Release"
            or provenance_data.get("commit") != manifest["source_sha"]
            or not str(provenance_data.get("ref", "")).startswith("refs/tags/v")
        ):
            raise ValueError(
                "RC/stable provenance must come from Desktop Release workflow"
            )
        provenance_run_id = provenance_data.get("run_id")
        if not isinstance(provenance_run_id, str):
            raise ValueError("provenance signature verification run ID is missing")
        validate_signature_evidence(
            manifest, provenance_data, archive_sha256, provenance_run_id
        )
        if (
            preverified_signature_run_id is not None
            and os.getenv("GITHUB_WORKFLOW") != "Desktop Stable Promotion"
        ):
            raise ValueError(
                "preverified signature verification is restricted to stable promotion"
            )
        if (
            preverified_signature_run_id is not None
            and provenance_run_id != preverified_signature_run_id
        ):
            raise ValueError("preverified signature run does not match provenance")
        verify_signatures(
            archive, manifest, verify=preverified_signature_run_id is None
        )
    return manifest


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--commit")
    parser.add_argument("--channel", choices=("development", "rc", "stable"))
    parser.add_argument("--allow-expired", action="store_true")
    parser.add_argument("--preverified-signature-run-id")
    return parser.parse_args()


if __name__ == "__main__":
    try:
        args = arguments()
        validate_manifest(
            args.manifest.resolve(),
            commit=args.commit,
            expected_channel=args.channel,
            allow_expired=args.allow_expired,
            preverified_signature_run_id=args.preverified_signature_run_id,
        )
    except (
        OSError,
        KeyError,
        StopIteration,
        ValueError,
        json.JSONDecodeError,
    ) as error:
        print(f"FAIL: {error}")
        raise SystemExit(1) from error
    print(f"PASS: verified release manifest {args.manifest}")
