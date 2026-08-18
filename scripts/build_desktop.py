#!/usr/bin/env python3
"""Build a reproducible SIMS desktop package for one native target."""

from __future__ import annotations

import argparse
import os
import platform
import re
import shutil
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

try:
    from scripts.desktop_common import (
        NODE_VERSION,
        NPM_VERSION,
        TARGETS,
        capture,
        copy_tree,
        finalise_release,
        package_name,
        run,
        safe_extract_tar,
        safe_extract_zip,
        sha256_file,
        write_json,
    )
except ModuleNotFoundError:
    from desktop_common import (
        NODE_VERSION,
        NPM_VERSION,
        TARGETS,
        capture,
        copy_tree,
        finalise_release,
        package_name,
        run,
        safe_extract_tar,
        safe_extract_zip,
        sha256_file,
        write_json,
    )

NODE_BASE_URL = f"https://nodejs.org/dist/v{NODE_VERSION}/"


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--target", choices=sorted(TARGETS), required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--node-cache", type=Path, default=Path(".cache/desktop-node"))
    parser.add_argument(
        "--channel", choices=("development", "rc", "stable"), default="development"
    )
    parser.add_argument(
        "--signing-status", choices=("unsigned", "signed"), default="unsigned"
    )
    parser.add_argument("--signer", default="")
    parser.add_argument("--stage-only", action="store_true")
    return parser.parse_args()


def validate_version(version: str) -> None:
    try:
        from scripts.desktop_common import SEMVER
    except ModuleNotFoundError:
        from desktop_common import SEMVER

    if not SEMVER.fullmatch(version):
        raise ValueError(f"invalid SemVer: {version}")


def validate_host(target: str) -> None:
    target_os = TARGETS[target]["os"]
    if target_os == "windows" and os.name != "nt":
        raise RuntimeError("Windows packages must be built on a Windows runner")
    if target_os == "macos" and sys.platform != "darwin":
        raise RuntimeError("macOS packages must be built on a macOS runner")
    machine = platform.machine().lower().replace("amd64", "x86_64")
    expected = TARGETS[target]["architecture"]
    if machine != expected:
        raise RuntimeError(f"target {target} requires {expected}, found {machine}")


def validate_source(repo_root: Path, source_sha: str) -> None:
    if not re.fullmatch(r"[0-9a-f]{40}", source_sha):
        raise ValueError("source SHA must be a full Git commit SHA")
    actual = capture(["git", "rev-parse", "HEAD"], cwd=repo_root)
    if actual != source_sha:
        raise ValueError(f"source SHA does not match checkout: {actual}")
    dirty = capture(
        ["git", "status", "--porcelain", "--untracked-files=no"], cwd=repo_root
    )
    if dirty:
        raise ValueError("desktop build requires a clean tracked checkout")
    untracked = capture(
        [
            "git",
            "ls-files",
            "--others",
            "--exclude-standard",
            "--",
            "apps/backend",
            "apps/frontend",
            "packaging",
            "packages",
            "scripts",
        ],
        cwd=repo_root,
    )
    if untracked:
        raise ValueError("desktop build inputs contain untracked files")


def download_node(target: str, cache_dir: Path) -> Path:
    target_info = TARGETS[target]
    archive = cache_dir / target_info["node_archive"]
    cache_dir.mkdir(parents=True, exist_ok=True)
    if not archive.exists():
        url = NODE_BASE_URL + archive.name
        with (
            urllib.request.urlopen(url, timeout=120) as response,
            archive.open("wb") as output,
        ):
            shutil.copyfileobj(response, output)
    if sha256_file(archive) != target_info["node_sha256"]:
        raise ValueError(f"Node archive checksum mismatch: {archive}")
    return archive


def extract_node(archive: Path, target: str, destination: Path) -> None:
    temporary = Path(tempfile.mkdtemp(prefix="sims-node-"))
    try:
        if archive.suffix == ".zip":
            with zipfile.ZipFile(archive) as source:
                safe_extract_zip(source, temporary)
        else:
            with tarfile.open(archive, "r:gz") as source:
                safe_extract_tar(source, temporary)
        root = next(temporary.iterdir())
        destination.mkdir(parents=True, exist_ok=True)
        if TARGETS[target]["os"] == "windows":
            shutil.copy2(root / "node.exe", destination / "node.exe")
        else:
            destination_bin = destination / "bin"
            destination_bin.mkdir()
            shutil.copy2(root / "bin" / "node", destination_bin / "node")
            (destination_bin / "node").chmod(0o755)
    finally:
        shutil.rmtree(temporary, ignore_errors=True)


def build_backend(repo_root: Path, package_dir: Path, target: str) -> None:
    backend = repo_root / "apps/backend"
    work = package_dir.parent / ".pyinstaller-work" / target
    dist = package_dir.parent / ".pyinstaller-dist" / target
    shutil.rmtree(work, ignore_errors=True)
    shutil.rmtree(dist, ignore_errors=True)
    spec = repo_root / "packaging/pyinstaller/sims_backend.spec"
    run(
        [
            "uv",
            "run",
            "--locked",
            "--group",
            "package",
            "pyinstaller",
            str(spec),
            "--noconfirm",
            "--clean",
            "--distpath",
            str(dist),
            "--workpath",
            str(work),
        ],
        cwd=backend,
    )
    executable = dist / ("sims-backend.exe" if os.name == "nt" else "sims-backend")
    if not executable.is_file():
        raise FileNotFoundError(executable)
    destination = package_dir / "backend" / executable.name
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(executable, destination)


def build_frontend(
    repo_root: Path, package_dir: Path, version: str, source_sha: str
) -> None:
    frontend = repo_root / "apps/frontend"
    node_version = capture(["node", "--version"], cwd=frontend)
    if node_version != f"v{NODE_VERSION}":
        raise RuntimeError(
            f"desktop build requires Node v{NODE_VERSION}, found {node_version}"
        )
    npm_version = capture(["npm", "--version"], cwd=frontend)
    if npm_version != NPM_VERSION:
        raise RuntimeError(
            f"desktop build requires npm {NPM_VERSION}, found {npm_version}"
        )
    run(["npm", "ci", "--ignore-scripts"], cwd=frontend)
    run(["npm", "rebuild"], cwd=frontend)
    environment = os.environ.copy()
    environment["NEXT_PUBLIC_APP_VERSION"] = version
    environment["NEXT_PUBLIC_BUILD_ID"] = source_sha[:12]
    run(["npm", "run", "build"], cwd=frontend, env=environment)
    standalone = frontend / ".next/standalone"
    static = frontend / ".next/static"
    if not (standalone / "server.js").is_file() or not static.is_dir():
        raise RuntimeError(
            "Next standalone build did not produce server.js and static assets"
        )
    destination = package_dir / "frontend"
    copy_tree(standalone, destination)
    copy_tree(static, destination / ".next/static")
    public = frontend / "public"
    if public.is_dir():
        copy_tree(public, destination / "public")


def write_package_metadata(
    package_dir: Path,
    source_sha: str,
    version: str,
    target: str,
    channel: str,
) -> None:
    write_json(
        package_dir / "release-metadata.json",
        {
            "schema_version": 1,
            "application": "SIMS",
            "version": version,
            "source_sha": source_sha,
            "target": target,
            "channel": channel,
            "label": "UNSIGNED-TEST" if channel == "development" else channel.upper(),
            "data_directory": {
                "windows": "%LOCALAPPDATA%\\SIMS",
                "macos": "~/Library/Application Support/SIMS",
            },
        },
    )


def write_launchers(package_dir: Path, target: str) -> None:
    if TARGETS[target]["os"] == "windows":
        launcher = package_dir / "start-sims.cmd"
        launcher.write_text(
            '@echo off\r\ncd /d "%~dp0"\r\nbackend\\sims-backend.exe\r\n',
            encoding="utf-8",
        )
        return
    launcher = package_dir / "start-sims.command"
    launcher.write_text(
        '#!/bin/sh\nset -eu\ncd "$(dirname "$0")"\nexec ./backend/sims-backend\n',
        encoding="utf-8",
    )
    launcher.chmod(0o755)


def build(args: argparse.Namespace) -> Path | None:
    repo_root = Path(__file__).resolve().parents[1]
    args.output = args.output.expanduser().resolve()
    args.node_cache = args.node_cache.expanduser().resolve()
    validate_version(args.version)
    validate_source(repo_root, args.source_sha)
    validate_host(args.target)
    if (
        args.channel != "development"
        and args.signing_status != "signed"
        and not args.stage_only
    ):
        raise ValueError("RC and stable packages require signing before finalisation")
    package_dir = args.output / package_name(args.version, args.target, args.channel)
    if args.output.exists() and any(args.output.iterdir()):
        raise FileExistsError(f"output directory must be empty: {args.output}")
    args.output.mkdir(parents=True, exist_ok=True)
    package_dir.mkdir()
    build_backend(repo_root, package_dir, args.target)
    build_frontend(repo_root, package_dir, args.version, args.source_sha)
    extract_node(
        download_node(args.target, args.node_cache), args.target, package_dir / "node"
    )
    write_package_metadata(
        package_dir, args.source_sha, args.version, args.target, args.channel
    )
    write_launchers(package_dir, args.target)
    copy_tree(repo_root / "packaging/desktop", package_dir / "docs")
    if args.stage_only:
        return None
    return finalise_release(
        repo_root=repo_root,
        package_dir=package_dir,
        output_dir=args.output,
        source_sha=args.source_sha,
        version=args.version,
        target=args.target,
        channel=args.channel,
        signing_status=args.signing_status,
        signer=args.signer,
    )


if __name__ == "__main__":
    try:
        result = build(arguments())
    except (FileExistsError, FileNotFoundError, RuntimeError, ValueError) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    if result:
        print(result)
