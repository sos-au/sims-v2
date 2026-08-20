#!/usr/bin/env python3
"""Build a reproducible SIMS desktop package for one native target."""

from __future__ import annotations

import argparse
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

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
    parser.add_argument(
        "--console",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="build backend with a visible console; default hides package console",
    )
    parser.add_argument(
        "--include-docs",
        action="store_true",
        help="include operator upgrade documentation in package",
    )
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


def build_backend(
    repo_root: Path, package_dir: Path, target: str, console: bool
) -> Path:
    backend = repo_root / "apps/backend"
    work = package_dir.parent / ".pyinstaller-work" / target
    dist = package_dir.parent / ".pyinstaller-dist" / target
    shutil.rmtree(work, ignore_errors=True)
    shutil.rmtree(dist, ignore_errors=True)
    spec = repo_root / "packaging/pyinstaller/sims_backend.spec"
    try:
        environment = os.environ.copy()
        environment["SIMS_PYINSTALLER_CONSOLE"] = "1" if console else "0"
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
            env=environment,
        )
        executable = dist / ("sims-backend.exe" if os.name == "nt" else "sims-backend")
        if not executable.is_file():
            raise FileNotFoundError(executable)
        destination = package_dir / "backend" / executable.name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(executable, destination)
        return destination
    finally:
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(dist, ignore_errors=True)
        for parent in (work.parent, dist.parent):
            if parent.is_dir() and not any(parent.iterdir()):
                parent.rmdir()


def source_migration_head(repo_root: Path) -> str:
    safe_values = {
        "APP_ENV": "development",
        "DB_URL": "sqlite:////tmp/sims-desktop-head-check.db",
        "PUBLIC_APP_ORIGIN": "http://localhost:3000",
        "SECRET_KEY": "desktop-migration-head-check-" + "x" * 32,
        "STORAGE_BACKEND": "local",
        "STORAGE_LOCAL_ROOT": "/tmp/sims-desktop-head-check-media",
    }
    previous = {name: os.environ.get(name) for name in safe_values}
    os.environ.update(safe_values)
    try:
        config = Config()
        config.set_main_option(
            "script_location", str(repo_root / "apps/backend/app/alembic")
        )
        head = ScriptDirectory.from_config(config).get_current_head()
        if head is None:
            raise RuntimeError("source migrations have no Alembic head")
        return head
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def validate_packaged_migrations(
    executable: Path, package_dir: Path, expected_head: str
) -> str:
    """Run migrations inside frozen executable against disposable SQLite data."""
    with tempfile.TemporaryDirectory(prefix="sims-desktop-migration-") as temporary:
        data_dir = Path(temporary)
        environment = os.environ.copy()
        environment.update(
            {
                "APP_ENV": "development",
                "DB_URL": f"sqlite:///{data_dir / 'sims.db'}",
                "SIMS_DATA_DIR": str(data_dir),
                "SIMS_FRONTEND_MANAGED": "1",
                "STORAGE_BACKEND": "local",
                "STORAGE_LOCAL_ROOT": str(data_dir / "media"),
            }
        )
        result = subprocess.run(
            [str(executable), "--migrate"],
            cwd=package_dir,
            env=environment,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        log_path = data_dir / "logs" / "sims-backend.log"
        log = log_path.read_text(encoding="utf-8") if log_path.is_file() else ""
        if result.returncode != 0:
            details = "\n".join(
                part for part in (result.stdout, result.stderr, log) if part.strip()
            )
            raise RuntimeError(f"packaged migrations failed:\n{details}")
        database = data_dir / "sims.db"
        if not database.is_file():
            raise RuntimeError("packaged migrations did not create SQLite database")
        connection = sqlite3.connect(database)
        try:
            revision = connection.execute(
                "SELECT version_num FROM alembic_version"
            ).fetchone()
        finally:
            connection.close()
        if revision is None or not revision[0]:
            raise RuntimeError("packaged migrations did not record Alembic revision")
        if revision[0] != expected_head:
            raise RuntimeError(
                f"packaged migrations stopped at {revision[0]}, expected {expected_head}"
            )
        print(f"PASS: packaged migrations reached revision {revision[0]}")
        return str(revision[0])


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
    include_docs: bool,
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
            "include_docs": include_docs,
            "label": "UNSIGNED-TEST" if channel == "development" else channel.upper(),
            "data_directory": {
                "windows": "%LOCALAPPDATA%\\SIMS",
                "macos": "~/Library/Application Support/SIMS",
            },
        },
    )


def validate_package_layout(package_dir: Path, target: str, include_docs: bool) -> None:
    executable = (
        "sims-backend.exe" if TARGETS[target]["os"] == "windows" else "sims-backend"
    )
    start_name = "start-sims.cmd" if TARGETS[target]["os"] == "windows" else "start-sims.command"
    stop_name = "stop-sims.cmd" if TARGETS[target]["os"] == "windows" else "stop-sims.command"
    expected = {
        "backend",
        "frontend",
        "node",
        start_name,
        stop_name,
        "release-metadata.json",
    }
    if include_docs:
        expected.add("docs")
    actual = {path.name for path in package_dir.iterdir()}
    if actual != expected:
        raise RuntimeError(
            "desktop package top-level entries differ: "
            f"unexpected={sorted(actual - expected)}, missing={sorted(expected - actual)}"
        )
    required_files = (
        package_dir / "backend" / executable,
        package_dir / "frontend" / "server.js",
        package_dir
        / "node"
        / ("node.exe" if TARGETS[target]["os"] == "windows" else "bin/node"),
        package_dir / start_name,
        package_dir / stop_name,
    )
    missing = [
        str(path.relative_to(package_dir)) for path in required_files if not path.is_file()
    ]
    if missing:
        raise RuntimeError(f"desktop package is missing required files: {missing}")


def write_launchers(package_dir: Path, target: str) -> None:
    if TARGETS[target]["os"] == "windows":
        launcher = package_dir / "start-sims.cmd"
        launcher.write_bytes(
            """@echo off
setlocal EnableExtensions
cd /d "%~dp0"
set "SIMS_DATA_DIR=%LOCALAPPDATA%\\SIMS"
set "BIND_PORT=8000"
set "SIMS_FRONTEND_PORT=3000"
set "PORT=%SIMS_FRONTEND_PORT%"
set "SIMS_FRONTEND_MANAGED=1"
set "SIMS_LOG_DIR=%SIMS_DATA_DIR%\\logs"
if not exist "%SIMS_LOG_DIR%" mkdir "%SIMS_LOG_DIR%" >nul 2>&1
start "SIMS Backend" /D "%~dp0backend" /B "%~dp0backend\\sims-backend.exe"
call :wait_for_url "http://127.0.0.1:8000/health" 60
if errorlevel 1 (
  echo SIMS backend did not become ready. See "%SIMS_LOG_DIR%\\sims-backend.log".
  call "%~dp0stop-sims.cmd" >nul 2>&1
  exit /b 1
)
start "SIMS Frontend" /D "%~dp0frontend" /B "%~dp0node\\node.exe" "%~dp0frontend\\server.js" 1>>"%SIMS_LOG_DIR%\\frontend.log" 2>&1
call :wait_for_url "http://127.0.0.1:%SIMS_FRONTEND_PORT%" 60
if errorlevel 1 (
  echo SIMS frontend did not become ready. See "%SIMS_LOG_DIR%\\frontend.log".
  call "%~dp0stop-sims.cmd" >nul 2>&1
  exit /b 1
)
start "" "http://localhost:%SIMS_FRONTEND_PORT%"
exit /b 0

:wait_for_url
set "WAIT_URL=%~1"
set /a WAIT_ATTEMPTS=%~2
for /L %%I in (1,1,%WAIT_ATTEMPTS%) do (
  powershell -NoProfile -ExecutionPolicy Bypass -Command "try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 1 '%WAIT_URL%' | Out-Null; exit 0 } catch { exit 1 }" >nul 2>&1
  if not errorlevel 1 exit /b 0
  timeout /t 1 /nobreak >nul
)
exit /b 1
""".replace("\n", "\r\n").encode()
        )
        stopper = package_dir / "stop-sims.cmd"
        stopper.write_bytes(
            """@echo off
setlocal EnableExtensions
cd /d "%~dp0"
set "SIMS_DATA_DIR=%LOCALAPPDATA%\\SIMS"
set "SIMS_LOG_DIR=%SIMS_DATA_DIR%\\logs"
if not exist "%SIMS_LOG_DIR%" mkdir "%SIMS_LOG_DIR%" >nul 2>&1
powershell -NoProfile -ExecutionPolicy Bypass -Command "$paths=@((Resolve-Path '%~dp0backend\\sims-backend.exe').Path,(Resolve-Path '%~dp0node\\node.exe').Path); Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and $paths -contains $_.ExecutablePath } | ForEach-Object { & taskkill /PID $_.ProcessId /T | Out-Null }"
timeout /t 2 /nobreak >nul
powershell -NoProfile -ExecutionPolicy Bypass -Command "$paths=@((Resolve-Path '%~dp0backend\\sims-backend.exe').Path,(Resolve-Path '%~dp0node\\node.exe').Path); Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and $paths -contains $_.ExecutablePath } | ForEach-Object { & taskkill /PID $_.ProcessId /T /F | Out-Null }"
"%~dp0backend\\sims-backend.exe" --checkpoint
if errorlevel 1 (
  echo SIMS stopped, but SQLite checkpoint failed. See "%SIMS_LOG_DIR%\\sims-backend.log".
  exit /b 1
)
echo SIMS stopped and SQLite WAL checkpoint completed.
""".replace("\n", "\r\n").encode()
        )
        return
    launcher = package_dir / "start-sims.command"
    launcher.write_text(
        """#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
export SIMS_DATA_DIR="${SIMS_DATA_DIR:-$HOME/Library/Application Support/SIMS}"
export BIND_PORT=8000
export SIMS_FRONTEND_PORT="${SIMS_FRONTEND_PORT:-3000}"
export PORT="$SIMS_FRONTEND_PORT"
export SIMS_FRONTEND_MANAGED=1
cleanup_on_error() {
  "$ROOT/stop-sims.command" >/dev/null 2>&1 || true
}
trap cleanup_on_error EXIT INT TERM
mkdir -p "$SIMS_DATA_DIR/logs"
"$ROOT/backend/sims-backend" >> "$SIMS_DATA_DIR/logs/sims-backend.log" 2>&1 &
printf '%s' "$!" > "$SIMS_DATA_DIR/.sims-backend.pid"
i=0
until curl --fail --silent "http://127.0.0.1:8000/health" >/dev/null; do
  i=$((i + 1))
  [ "$i" -lt 60 ] || { printf '%s\\n' 'SIMS backend did not become ready. See logs.' >&2; exit 1; }
  sleep 1
done
"$ROOT/node/bin/node" "$ROOT/frontend/server.js" >> "$SIMS_DATA_DIR/logs/frontend.log" 2>&1 &
printf '%s' "$!" > "$SIMS_DATA_DIR/.sims-frontend.pid"
i=0
until curl --fail --silent "http://127.0.0.1:$SIMS_FRONTEND_PORT" >/dev/null; do
  i=$((i + 1))
  [ "$i" -lt 60 ] || { printf '%s\\n' 'SIMS frontend did not become ready. See logs.' >&2; exit 1; }
  sleep 1
done
trap - EXIT INT TERM
open "http://localhost:$SIMS_FRONTEND_PORT"
""",
        encoding="utf-8",
    )
    launcher.chmod(0o755)
    stopper = package_dir / "stop-sims.command"
    stopper.write_text(
        """#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
export SIMS_DATA_DIR="${SIMS_DATA_DIR:-$HOME/Library/Application Support/SIMS}"
stop_pid_file() {
  file=$1
  expected=$2
  if [ -f "$file" ]; then
    pid=$(cat "$file")
    command=$(ps -p "$pid" -o command= 2>/dev/null || true)
    case "$command" in
      "$expected"*) kill "$pid" 2>/dev/null || true ;;
      *) rm -f "$file"; return ;;
    esac
    for _ in $(seq 1 10); do
      kill -0 "$pid" 2>/dev/null || break
      sleep 1
    done
    kill -9 "$pid" 2>/dev/null || true
    rm -f "$file"
  fi
}
stop_pid_file "$SIMS_DATA_DIR/.sims-frontend.pid" "$ROOT/node/bin/node"
stop_pid_file "$SIMS_DATA_DIR/.sims-backend.pid" "$ROOT/backend/sims-backend"
if pgrep -f -- "$ROOT/backend/sims-backend" >/dev/null 2>&1 || pgrep -f -- "$ROOT/node/bin/node" >/dev/null 2>&1; then
  printf '%s\\n' 'SIMS process did not stop; SQLite checkpoint skipped.' >&2
  exit 1
fi
"$ROOT/backend/sims-backend" --checkpoint
""",
        encoding="utf-8",
    )
    stopper.chmod(0o755)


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
    executable = build_backend(
        repo_root, package_dir, args.target, getattr(args, "console", False)
    )
    validate_packaged_migrations(
        executable, package_dir, source_migration_head(repo_root)
    )
    build_frontend(repo_root, package_dir, args.version, args.source_sha)
    extract_node(
        download_node(args.target, args.node_cache), args.target, package_dir / "node"
    )
    write_package_metadata(
        package_dir,
        args.source_sha,
        args.version,
        args.target,
        args.channel,
        getattr(args, "include_docs", False),
    )
    write_launchers(package_dir, args.target)
    if getattr(args, "include_docs", False):
        copy_tree(repo_root / "packaging/desktop", package_dir / "docs")
    validate_package_layout(
        package_dir, args.target, getattr(args, "include_docs", False)
    )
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
