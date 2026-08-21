"""Shared deterministic desktop packaging helpers."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import posixpath
import re
import shutil
import subprocess
import tarfile
import tomllib
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

NODE_VERSION = "24.18.0"
NPM_VERSION = "12.0.1"
MAX_PACKAGE_FILES = 100_000
MAX_PACKAGE_BYTES = 10 * 1024 * 1024 * 1024
SEMVER = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-(?:0|[1-9]\d*|[0-9A-Za-z-]*[A-Za-z-][0-9A-Za-z-]*)(?:\."
    r"(?:0|[1-9]\d*|[0-9A-Za-z-]*[A-Za-z-][0-9A-Za-z-]*))*)?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)
TARGETS: dict[str, dict[str, str]] = {
    "windows-x86_64": {
        "os": "windows",
        "architecture": "x86_64",
        "node_archive": f"node-v{NODE_VERSION}-win-x64.zip",
        "node_sha256": "0ae68406b42d7725661da979b1403ec9926da205c6770827f33aac9d8f26e821",
        "archive_suffix": ".zip",
    },
    "macos-arm64": {
        "os": "macos",
        "architecture": "arm64",
        "node_archive": f"node-v{NODE_VERSION}-darwin-arm64.tar.gz",
        "node_sha256": "e1a97e14c99c803e96c7339403282ea05a499c32f8d83defe9ef5ec66f979ed1",
        "archive_suffix": ".zip",
    },
    "macos-x86_64": {
        "os": "macos",
        "architecture": "x86_64",
        "node_archive": f"node-v{NODE_VERSION}-darwin-x64.tar.gz",
        "node_sha256": "dfd0dbd3e721503434df7b7205e719f61b3a3a31b2bcf9729b8b91fea240f080",
        "archive_suffix": ".zip",
    },
}


def resolve_command(command: list[str]) -> list[str]:
    if os.name == "nt" and command and command[0].lower() in {"npm", "npx"}:
        executable = command[0]
        if not executable.lower().endswith(".cmd"):
            executable += ".cmd"
        return [executable, *command[1:]]
    return command


def run(command: list[str], *, cwd: Path, env: dict[str, str] | None = None) -> None:
    subprocess.run(resolve_command(command), cwd=cwd, check=True, env=env)


def capture(command: list[str], *, cwd: Path) -> str:
    result = subprocess.run(
        resolve_command(command), cwd=cwd, check=True, text=True, capture_output=True
    )
    return result.stdout.strip()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def source_epoch(repo_root: Path, source_sha: str) -> int:
    return int(
        capture(["git", "show", "-s", "--format=%ct", source_sha], cwd=repo_root)
    )


def iso_time(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, UTC).isoformat().replace("+00:00", "Z")


def fixed_zip_datetime(epoch: int) -> tuple[int, int, int, int, int, int]:
    value = datetime.fromtimestamp(max(epoch, 315532800), UTC)
    return value.year, value.month, value.day, value.hour, value.minute, value.second


def deterministic_zip(source: Path, destination: Path, epoch: int) -> None:
    with zipfile.ZipFile(
        destination, "w", zipfile.ZIP_DEFLATED, compresslevel=9
    ) as archive:
        for path in sorted(source.rglob("*")):
            if not path.is_file():
                continue
            info = zipfile.ZipInfo(
                f"{source.name}/{path.relative_to(source).as_posix()}",
                fixed_zip_datetime(epoch),
            )
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (path.stat().st_mode & 0o777) << 16
            with path.open("rb") as content:
                archive.writestr(info, content.read())


def deterministic_tar_gz(source: Path, destination: Path, epoch: int) -> None:
    with destination.open("wb") as raw:
        with gzip.GzipFile(fileobj=raw, mode="wb", mtime=epoch) as compressed:
            with tarfile.open(fileobj=compressed, mode="w") as archive:
                for path in sorted(source.rglob("*")):
                    if not path.is_file():
                        continue
                    info = archive.gettarinfo(
                        str(path),
                        arcname=f"{source.name}/{path.relative_to(source).as_posix()}",
                    )
                    info.mtime = epoch
                    info.uid = info.gid = 0
                    info.uname = info.gname = "root"
                    with path.open("rb") as content:
                        archive.addfile(info, content)


def safe_extract_zip(archive: zipfile.ZipFile, destination: Path) -> None:
    root = destination.resolve()
    names: set[str] = set()
    file_count = 0
    total_bytes = 0
    for member in archive.infolist():
        name = member.filename.replace("\\", "/")
        if not name or name in names:
            raise ValueError(
                f"archive contains an empty or duplicate path: {member.filename}"
            )
        names.add(name)
        target = (destination / name).resolve()
        if root != target and root not in target.parents:
            raise ValueError(f"archive path escapes destination: {member.filename}")
        if member.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        file_count += 1
        total_bytes += member.file_size
        if file_count > MAX_PACKAGE_FILES or total_bytes > MAX_PACKAGE_BYTES:
            raise ValueError("archive exceeds bounded extraction limits")
        mode = (member.external_attr >> 16) & 0o170000
        if mode == 0o120000:
            raise ValueError("archive contains a symbolic link")
        target.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(member) as source, target.open("wb") as output:
            shutil.copyfileobj(source, output, length=1024 * 1024)


def safe_extract_tar(archive: tarfile.TarFile, destination: Path) -> None:
    root = destination.resolve()
    file_count = 0
    total_bytes = 0
    for member in archive.getmembers():
        target = (destination / member.name).resolve()
        if root != target and root not in target.parents:
            raise ValueError(f"archive path escapes destination: {member.name}")
        if member.islnk() or not (member.isdir() or member.isreg() or member.issym()):
            raise ValueError(f"archive contains an unsupported entry: {member.name}")
        if member.issym():
            link_target = posixpath.normpath(
                posixpath.join(posixpath.dirname(member.name), member.linkname)
            )
            if (
                link_target.startswith("/")
                or link_target == ".."
                or link_target.startswith("../")
            ):
                raise ValueError(
                    f"archive contains an unsafe symbolic link: {member.name}"
                )
        if member.isfile():
            file_count += 1
            total_bytes += member.size
            if file_count > MAX_PACKAGE_FILES or total_bytes > MAX_PACKAGE_BYTES:
                raise ValueError("archive exceeds bounded extraction limits")
    archive.extractall(destination, filter="data")


def copy_tree(source: Path, destination: Path) -> None:
    if not source.is_dir():
        raise FileNotFoundError(source)
    for path in source.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"symlink is not allowed in package input: {path}")
    shutil.copytree(source, destination, dirs_exist_ok=True)


def package_name(version: str, target: str, channel: str) -> str:
    label = "UNSIGNED-TEST" if channel == "development" else channel.upper()
    return f"SIMS-{version}-{target}-{label}"


def make_sbom(
    repo_root: Path,
    target: str,
    version: str,
    package_sha256: str,
) -> dict[str, Any]:
    backend_lock = tomllib.loads((repo_root / "apps/backend/uv.lock").read_text())
    frontend_lock = json.loads(
        (repo_root / "apps/frontend/package-lock.json").read_text(encoding="utf-8")
    )
    components: list[dict[str, str]] = []
    for package in backend_lock.get("package", []):
        if package["name"] == "sims-backend":
            continue
        components.append(
            {
                "type": "library",
                "name": package["name"],
                "version": package["version"],
                "purl": f"pkg:pypi/{package['name']}@{package['version']}",
            }
        )
    for path, package in frontend_lock.get("packages", {}).items():
        if not path.startswith("node_modules/") or "version" not in package:
            continue
        name = path.removeprefix("node_modules/").rsplit("/node_modules/", 1)[-1]
        components.append(
            {
                "type": "library",
                "name": name,
                "version": package["version"],
                "purl": f"pkg:npm/{name.replace('@', '%40', 1)}@{package['version']}",
            }
        )
    components.append({"type": "framework", "name": "node", "version": NODE_VERSION})
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "version": 1,
        "metadata": {
            "component": {"type": "application", "name": "SIMS", "version": version}
        },
        "properties": [
            {"name": "target", "value": target},
            {"name": "package_sha256", "value": package_sha256},
        ],
        "components": sorted(
            components, key=lambda item: (item["name"], item["version"])
        ),
    }


def finalise_release(
    *,
    repo_root: Path,
    package_dir: Path,
    output_dir: Path,
    source_sha: str,
    version: str,
    target: str,
    channel: str,
    signing_status: str,
    signer: str,
    signatures_verified: bool = False,
) -> Path:
    target_info = TARGETS[target]
    epoch = source_epoch(repo_root, source_sha)
    output_dir.mkdir(parents=True, exist_ok=True)
    archive = output_dir / f"{package_dir.name}{target_info['archive_suffix']}"
    if target_info["archive_suffix"] == ".zip":
        deterministic_zip(package_dir, archive, epoch)
    else:
        deterministic_tar_gz(package_dir, archive, epoch)

    package_sha256 = sha256_file(archive)
    signed_paths = []
    if signing_status == "signed":
        signed_paths = (
            ["backend/sims-backend.exe", "node/node.exe"]
            if target_info["os"] == "windows"
            else ["backend/sims-backend", "node/bin/node"]
        )
    signature_verification = None
    if signing_status == "signed":
        signature_verification = {
            "status": ("verified" if signatures_verified else "unverified"),
            "run_id": os.getenv("GITHUB_RUN_ID", "local"),
            "source_sha": source_sha,
            "target": target,
            "archive_sha256": package_sha256,
            "paths": signed_paths,
        }
    sbom = output_dir / f"{package_dir.name}.sbom.cdx.json"
    write_json(sbom, make_sbom(repo_root, target, version, package_sha256))
    provenance = output_dir / f"{package_dir.name}.provenance.json"
    write_json(
        provenance,
        {
            "schema_version": 1,
            "source_sha": source_sha,
            "target": target,
            "workflow": os.getenv("GITHUB_WORKFLOW", "local"),
            "workflow_ref": os.getenv("GITHUB_WORKFLOW_REF", "local"),
            "run_id": os.getenv("GITHUB_RUN_ID", "local"),
            "builder": os.getenv("GITHUB_ACTOR", "local"),
            "asset_sha256": {
                archive.name: sha256_file(archive),
                sbom.name: sha256_file(sbom),
            },
            "signature_verification": signature_verification,
            "repository": os.getenv("GITHUB_REPOSITORY", "local"),
            "ref": os.getenv("GITHUB_REF", "local"),
            "commit": source_sha,
        },
    )
    created_epoch = int(datetime.now(UTC).timestamp())
    created = iso_time(created_epoch)
    expires = (
        iso_time(created_epoch + 7 * 24 * 60 * 60) if channel == "development" else None
    )
    manifest = {
        "schema_version": 1,
        "kind": "sims-desktop-release",
        "channel": channel,
        "label": "UNSIGNED-TEST" if channel == "development" else channel.upper(),
        "source_sha": source_sha,
        "version": version,
        "target": {"name": target, **target_info},
        "created_at": created,
        "expires_at": expires,
        "package_root": package_dir.name,
        "signing": {"status": signing_status, "signer": signer, "paths": signed_paths},
        "artifacts": [
            {
                "path": archive.name,
                "sha256": sha256_file(archive),
                "size": archive.stat().st_size,
            },
            {
                "path": sbom.name,
                "sha256": sha256_file(sbom),
                "size": sbom.stat().st_size,
            },
            {
                "path": provenance.name,
                "sha256": sha256_file(provenance),
                "size": provenance.stat().st_size,
            },
        ],
    }
    manifest_path = output_dir / "release-manifest.json"
    write_json(manifest_path, manifest)
    checksums = output_dir / "checksums.sha256"
    checksums.write_text(
        "".join(
            f"{sha256_file(path)}  {path.name}\n"
            for path in sorted([archive, sbom, provenance])
        ),
        encoding="utf-8",
    )
    manifest["artifacts"].append(
        {
            "path": checksums.name,
            "sha256": sha256_file(checksums),
            "size": checksums.stat().st_size,
        }
    )
    write_json(manifest_path, manifest)
    return manifest_path
