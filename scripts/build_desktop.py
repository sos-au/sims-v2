#!/usr/bin/env python3
"""Build a reproducible SIMS desktop package for one native target."""

# Generated launcher commands stay single-line for Windows and PowerShell parsing.
# ruff: noqa: E501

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
MINIMUM_SQLITE_VERSION = (3, 50, 4)
WAL_SQLITE_VERSION = (3, 51, 3)


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--target", choices=sorted(TARGETS), required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--node-cache", type=Path, default=Path(".cache/desktop-node"))
    parser.add_argument("--channel", choices=("development", "rc", "stable"), default="development")
    parser.add_argument("--signing-status", choices=("unsigned", "signed"), default="unsigned")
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


def sqlite_journal_policy(version: tuple[int, ...]) -> str | None:
    """Journal mode for a packaged SQLite build, or None to refuse the build.

    The band is the same for every target. It previously applied to Windows
    only, while other targets had to match the pinned version exactly: that
    refused macOS on every available runner, and would have refused any SQLite
    newer than the pin.
    """
    if MINIMUM_SQLITE_VERSION <= version < WAL_SQLITE_VERSION:
        return "rollback"
    if version >= WAL_SQLITE_VERSION:
        return "wal"
    return None


def validate_sqlite_runtime(target: str) -> str:
    policy = sqlite_journal_policy(sqlite3.sqlite_version_info)
    if policy is not None:
        return policy
    minimum = ".".join(str(part) for part in MINIMUM_SQLITE_VERSION)
    raise RuntimeError(
        f"desktop build requires SQLite {minimum} or newer for {target}; current "
        f"interpreter reports {sqlite3.sqlite_version}. Use a compatible Python runtime."
    )


def validate_source(repo_root: Path, source_sha: str) -> None:
    if not re.fullmatch(r"[0-9a-f]{40}", source_sha):
        raise ValueError("source SHA must be a full Git commit SHA")
    actual = capture(["git", "rev-parse", "HEAD"], cwd=repo_root)
    if actual != source_sha:
        raise ValueError(f"source SHA does not match checkout: {actual}")
    dirty = capture(["git", "status", "--porcelain", "--untracked-files=no"], cwd=repo_root)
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
            "apps/kiosk",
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


def build_backend(repo_root: Path, package_dir: Path, target: str, console: bool) -> Path:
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
                "--python",
                sys.executable,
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
        config.set_main_option("script_location", str(repo_root / "apps/backend/app/alembic"))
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
    executable: Path,
    package_dir: Path,
    expected_head: str,
    target: str = "macos-arm64",
) -> str:
    """Run migrations inside frozen executable against disposable SQLite data."""
    with tempfile.TemporaryDirectory(prefix="sims-desktop-migration-") as temporary:
        data_dir = Path(temporary)
        environment = {
            key: os.environ[key]
            for key in (
                "PATH",
                "HOME",
                "USERPROFILE",
                "HOMEDRIVE",
                "HOMEPATH",
                "SYSTEMROOT",
                "TEMP",
                "TMP",
            )
            if os.environ.get(key)
        }
        environment.update(
            {
                "APP_ENV": "development",
                "DB_URL": f"sqlite:///{data_dir / 'sims.db'}",
                "SECRET_KEY": "desktop-migration-validation-" + "x" * 32,
                "SIMS_DATA_DIR": str(data_dir),
                "SIMS_FRONTEND_MANAGED": "1",
                "BIND_HOST": "127.0.0.1",
                "BIND_PORT": "8000",
                "SIMS_FRONTEND_PORT": "3000",
                "PUBLIC_APP_ORIGIN": "http://localhost:3000",
                "ALLOWED_ORIGINS": "http://localhost:3000",
                "TRUSTED_PROXY_IPS": "",
                "SESSION_COOKIE_DOMAIN": "",
                "BOOTSTRAP_ADMIN_USERNAMES": "",
                "STORAGE_BACKEND": "local",
                "STORAGE_LOCAL_ROOT": str(data_dir / "media"),
                "AZURE_STORAGE_CONNECTION_STRING": "",
                "AZURE_STORAGE_CONTAINER": "sims-files",
                "SIMS_SQLITE_VERSION_OUTPUT": str(data_dir / "sqlite-version.txt"),
            }
        )
        command = [str(executable), "--sqlite-version"]
        if executable.suffix == ".py":
            command.insert(0, sys.executable)
        version_result = subprocess.run(
            command,
            cwd=package_dir,
            env=environment,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        if version_result.returncode != 0:
            raise RuntimeError(
                "packaged backend SQLite version check failed: "
                f"{version_result.stderr.strip()}"
            )
        version_path = data_dir / "sqlite-version.txt"
        version_text = (
            version_path.read_text(encoding="utf-8").strip()
            if version_path.is_file()
            else version_result.stdout.strip()
        )
        try:
            reported_version = tuple(int(part) for part in version_text.split("."))
        except ValueError as error:
            raise RuntimeError(
                f"packaged backend reported invalid SQLite version: {version_text}"
            ) from error
        policy = sqlite_journal_policy(reported_version)
        if policy is None:
            raise RuntimeError(
                "packaged backend uses SQLite "
                f"{version_text or '[missing output]'}; "
                "no supported desktop SQLite policy matches target"
            )

        command = [str(executable), "--migrate"]
        if executable.suffix == ".py":
            command.insert(0, sys.executable)
        result = subprocess.run(
            command,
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
            revisions = connection.execute(
                "SELECT version_num FROM alembic_version ORDER BY version_num"
            ).fetchall()
            journal_mode = connection.execute("PRAGMA journal_mode").fetchone()
        finally:
            connection.close()
        if len(revisions) != 1 or revisions[0][0] != expected_head:
            actual = [row[0] for row in revisions]
            raise RuntimeError(f"packaged migrations recorded {actual}, expected [{expected_head}]")
        expected_mode = "delete" if policy == "rollback" else "wal"
        if journal_mode is None or journal_mode[0].lower() != expected_mode:
            actual_mode = journal_mode[0] if journal_mode else "[missing output]"
            raise RuntimeError(
                f"packaged backend uses journal mode {actual_mode}; expected {expected_mode}"
            )
        print(f"PASS: packaged migrations reached revision {expected_head}")
        return expected_head


def build_frontend(repo_root: Path, package_dir: Path, version: str, source_sha: str) -> None:
    frontend = repo_root / "apps/frontend"
    node_version = capture(["node", "--version"], cwd=frontend)
    if node_version != f"v{NODE_VERSION}":
        raise RuntimeError(f"desktop build requires Node v{NODE_VERSION}, found {node_version}")
    npm_version = capture(["npm", "--version"], cwd=frontend)
    if npm_version != NPM_VERSION:
        raise RuntimeError(f"desktop build requires npm {NPM_VERSION}, found {npm_version}")
    run(["npm", "ci", "--ignore-scripts"], cwd=frontend)
    run(["npm", "rebuild"], cwd=frontend)
    environment = os.environ.copy()
    environment["NEXT_PUBLIC_APP_VERSION"] = version
    environment["NEXT_PUBLIC_BUILD_ID"] = source_sha[:12]
    run(["npm", "run", "build"], cwd=frontend, env=environment)
    standalone = frontend / ".next/standalone"
    static = frontend / ".next/static"
    if not (standalone / "server.js").is_file() or not static.is_dir():
        raise RuntimeError("Next standalone build did not produce server.js and static assets")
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
    executable = "sims-backend.exe" if TARGETS[target]["os"] == "windows" else "sims-backend"
    start_name = "start-sims.cmd" if TARGETS[target]["os"] == "windows" else "start-sims.command"
    stop_name = "stop-sims.cmd" if TARGETS[target]["os"] == "windows" else "stop-sims.command"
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
    actual = {path.name for path in package_dir.iterdir()}
    if actual != expected:
        raise RuntimeError(
            "desktop package top-level entries differ: "
            f"unexpected={sorted(actual - expected)}, missing={sorted(expected - actual)}"
        )
    required_files = (
        package_dir / "backend" / executable,
        package_dir / "backend" / "sims-config.env",
        package_dir / "frontend" / "server.js",
        package_dir / "frontend" / "log-wrapper.js",
        package_dir / "kiosk" / "config.py",
        package_dir / "kiosk" / "scanner.py",
        package_dir / "Readme.txt",
        package_dir / "node" / ("node.exe" if TARGETS[target]["os"] == "windows" else "bin/node"),
        package_dir / start_name,
        package_dir / stop_name,
    )
    missing = [str(path.relative_to(package_dir)) for path in required_files if not path.is_file()]
    if missing:
        raise RuntimeError(f"desktop package is missing required files: {missing}")


def write_frontend_log_wrapper(package_dir: Path) -> None:
    wrapper = package_dir / "frontend" / "log-wrapper.js"
    wrapper.parent.mkdir(parents=True, exist_ok=True)
    wrapper.write_text(
        """const { spawn } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");

const MAX_LOG_BYTES = 10 * 1024 * 1024;
const LOG_RETENTION_BYTES = MAX_LOG_BYTES / 2;
const logPath = process.env.SIMS_FRONTEND_LOG;
const serverPath = process.env.SIMS_FRONTEND_SERVER;

if (!logPath || !serverPath) {
  process.stderr.write("SIMS frontend log configuration is missing\\n");
  process.exit(1);
}

fs.mkdirSync(path.dirname(logPath), { recursive: true });

function writeLog(chunk) {
  fs.appendFileSync(logPath, chunk);
  const size = fs.statSync(logPath).size;
  if (size > MAX_LOG_BYTES) {
    const content = fs.readFileSync(logPath);
    fs.writeFileSync(logPath, content.subarray(-LOG_RETENTION_BYTES));
  }
}

const child = spawn(process.execPath, [serverPath], {
  cwd: path.dirname(serverPath),
  env: process.env,
  stdio: ["ignore", "pipe", "pipe"],
});

child.stdout.on("data", writeLog);
child.stderr.on("data", writeLog);
child.on("error", (error) => {
  writeLog(`${error.stack || error}\\n`);
  process.exitCode = 1;
});
child.on("close", (code) => process.exit(code ?? 1));

for (const signal of ["SIGINT", "SIGTERM"]) {
  process.on(signal, () => {
    child.kill(signal);
    setTimeout(() => process.exit(1), 10000).unref();
  });
}
""",
        encoding="utf-8",
    )


STATE_CONFIG_TEMPLATE = """\
# SIMS state settings
#
# Each setting is one NAME=value line. Lines starting with # are comments.
# To use a setting, delete the "# " in front of it and replace the example
# value with this server's own address. Save as UTF-8 (not "UTF-8 with BOM"),
# then run stop-sims and start-sims.
#
# start-sims copies this file into the SIMS data folder only when at least one
# setting is in use. While every setting stays commented out, the copy already
# in the data folder is kept, so a new package keeps your earlier values.
#
# Address printed in ID-card QR codes. Phones and kiosks that scan a card open
# this address, so they must be able to reach it. Without it, cards point to
# http://localhost:3000, which only this computer can open.
# PUBLIC_APP_ORIGIN=http://192.168.1.50:3000
#
# Address other computers open SIMS at, exactly as their browser shows it,
# including http:// or https:// and any port. Separate several addresses with
# commas. Saves from any other address are refused. Without it, only
# http://localhost:3000 can save.
# ALLOWED_ORIGINS=http://192.168.1.50:3000
#
# Lets SIMS see each user's own computer address when requests arrive through
# the web interface or a reverse proxy on this computer. Without it, a few
# wrong passwords from one user can block sign-in for every user.
# TRUSTED_PROXY_IPS=127.0.0.1
#
# Detail written to logs\\sims-backend.log. Use DEBUG only while you
# investigate a problem. Without it, INFO.
# LOG_LEVEL=DEBUG
"""


def write_state_config_template(package_dir: Path) -> None:
    # Every setting stays commented out: the launcher skips copying a file with
    # no active setting, so an untouched template never replaces the values an
    # operator already saved in the data folder.
    config = package_dir / "backend" / "sims-config.env"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(STATE_CONFIG_TEMPLATE, encoding="ascii", newline="\r\n")


def write_launchers(package_dir: Path, target: str) -> None:
    if TARGETS[target]["os"] == "windows":
        launcher = package_dir / "start-sims.cmd"
        launcher.write_bytes(
            """@echo off
setlocal EnableExtensions
cd /d "%~dp0"
if not defined SIMS_DATA_DIR set "SIMS_DATA_DIR=%LOCALAPPDATA%\\SIMS"
set "SIMS_START_LOCK=%SIMS_DATA_DIR%\\startup.lock"
set "SIMS_START_OWNER=%SIMS_START_LOCK%\\owner"
set "SIMS_DB_PATH=%SIMS_DATA_DIR:\\=/%/sims.db"
set "DB_URL=sqlite:///%SIMS_DB_PATH%"
set "STORAGE_BACKEND=local"
set "STORAGE_LOCAL_ROOT=%SIMS_DATA_DIR%\\media"
set "APP_ENV=development"
set "SECRET_KEY="
if not exist "%SIMS_DATA_DIR%" mkdir "%SIMS_DATA_DIR%" >nul 2>&1
if exist "%~dp0backend\\sims-config.env" findstr /R /C:"^ *[A-Z_a-z]" "%~dp0backend\\sims-config.env" >nul && (
  copy /Y "%~dp0backend\\sims-config.env" "%SIMS_DATA_DIR%\\sims-config.env" >nul || (
    echo SIMS could not copy backend\\sims-config.env into "%SIMS_DATA_DIR%".
    exit /b 1
  )
)
set "BIND_PORT=8000"
set "SIMS_FRONTEND_PORT=3000"
set "PORT=%SIMS_FRONTEND_PORT%"
set "HOSTNAME=0.0.0.0"
set "SIMS_FRONTEND_MANAGED=1"
set "SIMS_LOG_DIR=%SIMS_DATA_DIR%\\logs"
if not exist "%SIMS_LOG_DIR%" mkdir "%SIMS_LOG_DIR%" >nul 2>&1
set "BACKEND_EXE=%~dp0backend\\sims-backend.exe"
set "BACKEND_DIR=%~dp0backend"
set "BACKEND_PID=%SIMS_DATA_DIR%\\backend.pid"
set "NODE_EXE=%~dp0node\\node.exe"
set "FRONTEND_DIR=%~dp0frontend"
set "FRONTEND_SERVER=%~dp0frontend\\server.js"
set "FRONTEND_WRAPPER=%~dp0frontend\\log-wrapper.js"
set "FRONTEND_PID=%SIMS_DATA_DIR%\\frontend.pid"
set "SIMS_FRONTEND_LOG=%SIMS_LOG_DIR%\\frontend.log"
set "SIMS_FRONTEND_SERVER=%FRONTEND_SERVER%"
set "SIMS_FRONTEND_WRAPPER=%FRONTEND_WRAPPER%"
2>nul mkdir "%SIMS_START_LOCK%"
if errorlevel 1 (
  timeout /t 1 /nobreak >nul
  call :assert_lock_owner >nul 2>&1
  if not errorlevel 1 (
    echo SIMS startup is already in progress.
    exit /b 1
  )
  call :assert_process "%BACKEND_PID%" "%BACKEND_EXE%" >nul 2>&1
  if not errorlevel 1 (
    echo SIMS backend is already starting or running.
    exit /b 1
  )
  call :assert_process "%FRONTEND_PID%" "%NODE_EXE%" >nul 2>&1
  if not errorlevel 1 (
    echo SIMS frontend is already starting or running.
    exit /b 1
  )
  del /q "%SIMS_START_OWNER%" >nul 2>&1
  rmdir /q "%SIMS_START_LOCK%" >nul 2>&1
  2>nul mkdir "%SIMS_START_LOCK%"
  if errorlevel 1 (
    echo SIMS startup is already in progress.
    exit /b 1
  )
)
call :write_lock_owner
if errorlevel 1 (
  del /q "%SIMS_START_OWNER%" >nul 2>&1
  rmdir /q "%SIMS_START_LOCK%" >nul 2>&1
  echo SIMS startup lock could not be established.
  exit /b 1
)
set "SIMS_START_LOCK_HELD=1"
if exist "%BACKEND_PID%" (
  call :assert_process "%BACKEND_PID%" "%BACKEND_EXE%" >nul 2>&1
  if not errorlevel 1 (
    echo SIMS backend is already running.
    del /q "%SIMS_START_OWNER%" >nul 2>&1
    rmdir /q "%SIMS_START_LOCK%" >nul 2>&1
    exit /b 1
  )
  del /q "%BACKEND_PID%" >nul 2>&1
)
if exist "%FRONTEND_PID%" (
  call :assert_process "%FRONTEND_PID%" "%NODE_EXE%" >nul 2>&1
  if not errorlevel 1 (
    echo SIMS frontend is already running.
    del /q "%SIMS_START_OWNER%" >nul 2>&1
    rmdir /q "%SIMS_START_LOCK%" >nul 2>&1
    exit /b 1
  )
  del /q "%FRONTEND_PID%" >nul 2>&1
)
powershell -NoProfile -ExecutionPolicy Bypass -Command "$p=Start-Process -FilePath $env:BACKEND_EXE -WorkingDirectory $env:BACKEND_DIR -WindowStyle Hidden -PassThru; Set-Content -Path $env:BACKEND_PID -Value ('{0}|{1}' -f $p.Id, $p.StartTime.ToUniversalTime().Ticks)"
call :wait_for_url "http://127.0.0.1:%BIND_PORT%/health" 60
if errorlevel 1 (
  echo SIMS backend did not become ready. See "%SIMS_LOG_DIR%\\sims-backend.log".
  call "%~dp0stop-sims.cmd" >nul 2>&1
  exit /b 1
)
call :assert_process "%BACKEND_PID%" "%BACKEND_EXE%"
if errorlevel 1 (
  echo SIMS backend process is not running. See "%SIMS_LOG_DIR%\\sims-backend.log".
  call "%~dp0stop-sims.cmd" >nul 2>&1
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -Command "$p=Start-Process -FilePath $env:NODE_EXE -ArgumentList @([char]34 + $env:FRONTEND_WRAPPER + [char]34) -WorkingDirectory $env:FRONTEND_DIR -WindowStyle Hidden -PassThru; Set-Content -Path $env:FRONTEND_PID -Value ('{0}|{1}' -f $p.Id, $p.StartTime.ToUniversalTime().Ticks)"
call :wait_for_url "http://127.0.0.1:%SIMS_FRONTEND_PORT%" 60
if errorlevel 1 (
  echo SIMS frontend did not become ready. See "%SIMS_LOG_DIR%\\frontend.log".
  call "%~dp0stop-sims.cmd" >nul 2>&1
  exit /b 1
)
call :assert_process "%FRONTEND_PID%" "%NODE_EXE%"
if errorlevel 1 (
  echo SIMS frontend process is not running. See "%SIMS_LOG_DIR%\\frontend.log".
  call "%~dp0stop-sims.cmd" >nul 2>&1
  exit /b 1
)
del /q "%SIMS_START_OWNER%" >nul 2>&1
rmdir /q "%SIMS_START_LOCK%" >nul 2>&1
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

:write_lock_owner
set "SIMS_START_OWNER_TMP=%SIMS_START_LOCK%\\owner.%RANDOM%.tmp"
for /f "delims=" %%A in ('powershell -NoProfile -Command "$p=Get-CimInstance Win32_Process -Filter ('ProcessId = ' + $PID); $owner=Get-Process -Id $p.ParentProcessId; '{0}|{1}' -f $owner.Id, $owner.StartTime.ToUniversalTime().Ticks"') do > "%SIMS_START_OWNER_TMP%" echo %%A
if not exist "%SIMS_START_OWNER_TMP%" exit /b 1
move /y "%SIMS_START_OWNER_TMP%" "%SIMS_START_OWNER%" >nul
if errorlevel 1 (
  del /q "%SIMS_START_OWNER_TMP%" >nul 2>&1
  exit /b 1
)
exit /b 0

:assert_lock_owner
powershell -NoProfile -ExecutionPolicy Bypass -Command "$record=Get-Content $env:SIMS_START_OWNER; $parts=$record -split '\\|',2; $process=Get-Process -Id ([int]$parts[0]) -ErrorAction SilentlyContinue; if ($parts.Count -ne 2 -or -not $process -or [long]$parts[1] -ne $process.StartTime.ToUniversalTime().Ticks) { exit 1 }"
if errorlevel 1 exit /b 1
exit /b 0

:assert_process
set "ASSERT_PID_FILE=%~1"
set "ASSERT_EXE=%~2"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$record=Get-Content $env:ASSERT_PID_FILE; $parts=$record -split '\\|',2; $processId=[int]$parts[0]; $process=Get-CimInstance Win32_Process -Filter ('ProcessId = ' + $processId); $expected=(Resolve-Path $env:ASSERT_EXE).Path; $started=Get-Process -Id $processId -ErrorAction SilentlyContinue; if ($parts.Count -ne 2 -or -not $process -or -not $started -or $process.ExecutablePath -ne $expected -or [long]$parts[1] -ne $started.StartTime.ToUniversalTime().Ticks) { exit 1 }"
if errorlevel 1 exit /b 1
exit /b 0
""".replace("\n", "\r\n").encode()
        )
        stopper = package_dir / "stop-sims.cmd"
        stopper.write_bytes(
            """@echo off
setlocal EnableExtensions
cd /d "%~dp0"
if not defined SIMS_DATA_DIR set "SIMS_DATA_DIR=%LOCALAPPDATA%\\SIMS"
set "SIMS_START_LOCK=%SIMS_DATA_DIR%\\startup.lock"
set "SIMS_START_OWNER=%SIMS_START_LOCK%\\owner"
set "SIMS_DB_PATH=%SIMS_DATA_DIR:\\=/%/sims.db"
set "DB_URL=sqlite:///%SIMS_DB_PATH%"
set "STORAGE_BACKEND=local"
set "STORAGE_LOCAL_ROOT=%SIMS_DATA_DIR%\\media"
set "APP_ENV=development"
set "SECRET_KEY="
set "SIMS_LOG_DIR=%SIMS_DATA_DIR%\\logs"
if not exist "%SIMS_LOG_DIR%" mkdir "%SIMS_LOG_DIR%" >nul 2>&1
set "BACKEND_EXE=%~dp0backend\\sims-backend.exe"
set "NODE_EXE=%~dp0node\\node.exe"
set "BACKEND_PID=%SIMS_DATA_DIR%\\backend.pid"
set "FRONTEND_PID=%SIMS_DATA_DIR%\\frontend.pid"
if not defined SIMS_START_LOCK_HELD (
  2>nul mkdir "%SIMS_START_LOCK%"
  if errorlevel 1 (
    timeout /t 1 /nobreak >nul
    call :assert_lock_owner >nul 2>&1
    if not errorlevel 1 (
      echo SIMS startup or stop is already in progress.
      exit /b 1
    )
    del /q "%SIMS_START_OWNER%" >nul 2>&1
    rmdir /q "%SIMS_START_LOCK%" >nul 2>&1
    2>nul mkdir "%SIMS_START_LOCK%"
    if errorlevel 1 (
      echo SIMS startup or stop is already in progress.
      exit /b 1
    )
  )
  call :write_lock_owner
  if errorlevel 1 (
    rmdir /q "%SIMS_START_LOCK%" >nul 2>&1
    echo SIMS stop lock could not be established.
    exit /b 1
  )
) else (
  call :assert_lock_owner >nul 2>&1
  if errorlevel 1 (
    echo SIMS stop lock ownership could not be verified.
    exit /b 1
  )
)
powershell -NoProfile -ExecutionPolicy Bypass -Command "$paths=@((Resolve-Path $env:BACKEND_EXE).Path,(Resolve-Path $env:NODE_EXE).Path); $owned=@(); foreach($file in @($env:BACKEND_PID,$env:FRONTEND_PID)){if(Test-Path $file){$record=Get-Content $file; $parts=$record -split '\\|',2; if($parts.Count -eq 2){$processId=[int]$parts[0]; $process=Get-CimInstance Win32_Process -Filter ('ProcessId = ' + $processId); $expected=if($file -eq $env:BACKEND_PID){$paths[0]}else{$paths[1]}; $started=Get-Process -Id $processId -ErrorAction SilentlyContinue; if($process -and $started -and $process.ExecutablePath -eq $expected -and [long]$parts[1] -eq $started.StartTime.ToUniversalTime().Ticks){$owned += $processId}}}}; $owned | ForEach-Object { taskkill /PID $_ /T /F 2>$null | Out-Null }"
timeout /t 2 /nobreak >nul
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $paths=@((Resolve-Path $env:BACKEND_EXE).Path,(Resolve-Path $env:NODE_EXE).Path); if (Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -in $paths }) { exit 1 }"
if errorlevel 1 (
  echo SIMS process did not stop; SQLite checkpoint skipped.
  exit /b 1
)
"%BACKEND_EXE%" --checkpoint
if errorlevel 1 (
  echo SIMS stopped, but SQLite checkpoint failed. See "%SIMS_LOG_DIR%\\sims-backend.log".
  exit /b 1
)
echo SIMS stopped and SQLite checkpoint completed.
del /q "%SIMS_START_OWNER%" >nul 2>&1
rmdir /q "%SIMS_START_LOCK%" >nul 2>&1
exit /b 0

:write_lock_owner
set "SIMS_START_OWNER_TMP=%SIMS_START_LOCK%\\owner.%RANDOM%.tmp"
for /f "delims=" %%A in ('powershell -NoProfile -Command "$p=Get-CimInstance Win32_Process -Filter ('ProcessId = ' + $PID); $owner=Get-Process -Id $p.ParentProcessId; '{0}|{1}' -f $owner.Id, $owner.StartTime.ToUniversalTime().Ticks"') do > "%SIMS_START_OWNER_TMP%" echo %%A
if not exist "%SIMS_START_OWNER_TMP%" exit /b 1
move /y "%SIMS_START_OWNER_TMP%" "%SIMS_START_OWNER%" >nul
if errorlevel 1 (
  del /q "%SIMS_START_OWNER_TMP%" >nul 2>&1
  exit /b 1
)
exit /b 0

:assert_lock_owner
powershell -NoProfile -ExecutionPolicy Bypass -Command "$record=Get-Content $env:SIMS_START_OWNER; $parts=$record -split '\\|',2; $process=Get-Process -Id ([int]$parts[0]) -ErrorAction SilentlyContinue; if ($parts.Count -ne 2 -or -not $process -or [long]$parts[1] -ne $process.StartTime.ToUniversalTime().Ticks) { exit 1 }"
if errorlevel 1 exit /b 1
exit /b 0
""".replace("\n", "\r\n").encode()
        )
        return
    launcher = package_dir / "start-sims.command"
    launcher.write_text(
        """#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
export SIMS_DATA_DIR="${SIMS_DATA_DIR:-$HOME/Library/Application Support/SIMS}"
export DB_URL="sqlite:///$SIMS_DATA_DIR/sims.db"
export STORAGE_BACKEND=local
export STORAGE_LOCAL_ROOT="$SIMS_DATA_DIR/media"
export APP_ENV=development
unset SECRET_KEY
export BIND_PORT=8000
export SIMS_FRONTEND_PORT=3000
export PORT="$SIMS_FRONTEND_PORT"
export HOSTNAME=0.0.0.0
export SIMS_FRONTEND_MANAGED=1
export SIMS_FRONTEND_SERVER="$ROOT/frontend/server.js"
export SIMS_FRONTEND_WRAPPER="$ROOT/frontend/log-wrapper.js"
export SIMS_FRONTEND_LOG="$SIMS_DATA_DIR/logs/frontend.log"
cleanup_on_error() {
  SIMS_START_LOCK_HELD=1 "$ROOT/stop-sims.command" >/dev/null 2>&1 || true
}
reject_existing() {
  file=$1
  expected=$2
  [ -f "$file" ] || return 0
  record=$(cat "$file")
  pid=${record%%|*}
  expected_start=${record#*|}
  current_start=$(ps -p "$pid" -o lstart= 2>/dev/null || true)
  if [ "$current_start" = "$expected_start" ] && owns_executable "$pid" "$expected"; then
    printf '%s\\n' 'SIMS instance is already running.' >&2
    return 1
  fi
  rm -f "$file"
}
owns_executable() {
  pid=$1
  expected=$2
  while IFS= read -r line; do
    [ "$line" = "n$expected" ] && return 0
  done <<EOF
$(lsof -p "$pid" -a -d txt -Fn 2>/dev/null || true)
EOF
  return 1
}
mkdir -p "$SIMS_DATA_DIR/logs"
if [ -f "$ROOT/backend/sims-config.env" ] \\
  && grep -Eq '^[[:space:]]*[A-Za-z_]' "$ROOT/backend/sims-config.env"; then
  cp "$ROOT/backend/sims-config.env" "$SIMS_DATA_DIR/sims-config.env" || {
    printf '%s\\n' "SIMS could not copy backend/sims-config.env into $SIMS_DATA_DIR." >&2
    exit 1
  }
fi
start_lock="$SIMS_DATA_DIR/.startup.lock"
lock_owner_live() {
  [ -f "$start_lock/owner" ] || return 1
  owner_record=$(cat "$start_lock/owner")
  owner_pid=${owner_record%%|*}
  owner_start=${owner_record#*|}
  current_start=$(ps -p "$owner_pid" -o lstart= 2>/dev/null || true)
  [ "$current_start" = "$owner_start" ] && kill -0 "$owner_pid" 2>/dev/null
}
write_lock_owner() {
  owner_tmp="$start_lock/owner.$$"
  if ! printf '%s|%s' "$$" "$(ps -p "$$" -o lstart=)" > "$owner_tmp"; then
    rm -f "$owner_tmp"
    return 1
  fi
  mv -f "$owner_tmp" "$start_lock/owner"
}
acquire_start_lock() {
  if mkdir "$start_lock" 2>/dev/null; then
    if ! write_lock_owner; then
      rmdir "$start_lock" 2>/dev/null || true
      return 1
    fi
    return 0
  fi
  [ -f "$start_lock/owner" ] || return 1
  lock_owner_live && return 1
  sleep 1
  lock_owner_live && return 1
  if ! reject_existing "$SIMS_DATA_DIR/.sims-backend.pid" "$ROOT/backend/sims-backend" ||
    ! reject_existing "$SIMS_DATA_DIR/.sims-frontend.pid" "$ROOT/node/bin/node"; then
    return 1
  fi
  rmdir "$start_lock" 2>/dev/null || return 1
  mkdir "$start_lock" 2>/dev/null || return 1
  if ! write_lock_owner; then
    rmdir "$start_lock" 2>/dev/null || true
    return 1
  fi
}
if ! acquire_start_lock; then
  printf '%s\\n' 'SIMS startup is already in progress.' >&2
  exit 1
fi
trap cleanup_on_error EXIT INT TERM
if ! reject_existing "$SIMS_DATA_DIR/.sims-backend.pid" "$ROOT/backend/sims-backend" ||
  ! reject_existing "$SIMS_DATA_DIR/.sims-frontend.pid" "$ROOT/node/bin/node"; then
  rm -f "$start_lock/owner"
  rmdir "$start_lock" 2>/dev/null || true
  trap - EXIT INT TERM
  exit 1
fi
"$ROOT/backend/sims-backend" &
printf '%s|%s' "$!" "$(ps -p "$!" -o lstart=)" > "$SIMS_DATA_DIR/.sims-backend.pid"
i=0
until curl --fail --silent --connect-timeout 1 --max-time 2 "http://127.0.0.1:$BIND_PORT/health" >/dev/null; do
  i=$((i + 1))
  [ "$i" -lt 60 ] || { printf '%s\\n' 'SIMS backend did not become ready. See logs.' >&2; exit 1; }
  sleep 1
done
backend_record=$(cat "$SIMS_DATA_DIR/.sims-backend.pid")
backend_pid=${backend_record%%|*}
backend_start=${backend_record#*|}
backend_current_start=$(ps -p "$backend_pid" -o lstart= 2>/dev/null || true)
[ "$backend_current_start" = "$backend_start" ] &&
  owns_executable "$backend_pid" "$ROOT/backend/sims-backend" || {
    printf '%s\\n' 'SIMS backend process stopped unexpectedly.' >&2
    exit 1
  }
"$ROOT/node/bin/node" "$SIMS_FRONTEND_WRAPPER" &
printf '%s|%s' "$!" "$(ps -p "$!" -o lstart=)" > "$SIMS_DATA_DIR/.sims-frontend.pid"
i=0
until curl --fail --silent --connect-timeout 1 --max-time 2 "http://127.0.0.1:$SIMS_FRONTEND_PORT" >/dev/null; do
  i=$((i + 1))
  [ "$i" -lt 60 ] || { printf '%s\\n' 'SIMS frontend did not become ready. See logs.' >&2; exit 1; }
  sleep 1
done
frontend_record=$(cat "$SIMS_DATA_DIR/.sims-frontend.pid")
frontend_pid=${frontend_record%%|*}
frontend_start=${frontend_record#*|}
frontend_current_start=$(ps -p "$frontend_pid" -o lstart= 2>/dev/null || true)
[ "$frontend_current_start" = "$frontend_start" ] &&
  owns_executable "$frontend_pid" "$ROOT/node/bin/node" || {
    printf '%s\\n' 'SIMS frontend process stopped unexpectedly.' >&2
    exit 1
  }
rm -f "$start_lock/owner"
rmdir "$start_lock"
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
start_lock="$SIMS_DATA_DIR/.startup.lock"
export DB_URL="sqlite:///$SIMS_DATA_DIR/sims.db"
export STORAGE_BACKEND=local
export STORAGE_LOCAL_ROOT="$SIMS_DATA_DIR/media"
export APP_ENV=development
unset SECRET_KEY
mkdir -p "$SIMS_DATA_DIR"
lock_owner_live() {
  [ -f "$start_lock/owner" ] || return 1
  owner_record=$(cat "$start_lock/owner")
  owner_pid=${owner_record%%|*}
  owner_start=${owner_record#*|}
  current_start=$(ps -p "$owner_pid" -o lstart= 2>/dev/null || true)
  [ "$current_start" = "$owner_start" ] && kill -0 "$owner_pid" 2>/dev/null
}
write_lock_owner() {
  owner_tmp="$start_lock/owner.$$"
  if ! printf '%s|%s' "$$" "$(ps -p "$$" -o lstart=)" > "$owner_tmp"; then
    rm -f "$owner_tmp"
    return 1
  fi
  mv -f "$owner_tmp" "$start_lock/owner"
}
acquire_stop_lock() {
  if [ "${SIMS_START_LOCK_HELD:-}" = 1 ]; then
    lock_owner_live
    return
  fi
  if mkdir "$start_lock" 2>/dev/null; then
    write_lock_owner || return 1
    return 0
  fi
  lock_owner_live && return 1
  rm -f "$start_lock/owner"
  rmdir "$start_lock" 2>/dev/null || return 1
  mkdir "$start_lock" 2>/dev/null || return 1
  write_lock_owner || return 1
}
if ! acquire_stop_lock; then
  printf '%s\\n' 'SIMS startup or stop is already in progress.' >&2
  exit 1
fi
has_process() {
  expected=$1
  while IFS= read -r command; do
    case "$command" in
      "$expected"|"$expected "*) return 0 ;;
    esac
  done <<EOF
$(ps -axo command=)
EOF
  return 1
}
owns_executable() {
  pid=$1
  expected=$2
  while IFS= read -r line; do
    [ "$line" = "n$expected" ] && return 0
  done <<EOF
$(lsof -p "$pid" -a -d txt -Fn 2>/dev/null || true)
EOF
  return 1
}
stop_pid_file() {
  file=$1
  expected=$2
  if [ -f "$file" ]; then
    record=$(cat "$file")
    pid=${record%%|*}
    expected_start=${record#*|}
    current_start=$(ps -p "$pid" -o lstart= 2>/dev/null || true)
    [ "$current_start" = "$expected_start" ] || { rm -f "$file"; return; }
    owns_executable "$pid" "$expected" || { rm -f "$file"; return; }
    kill "$pid" 2>/dev/null || true
    for _ in $(seq 1 10); do
      kill -0 "$pid" 2>/dev/null || break
      sleep 1
    done
    current_start=$(ps -p "$pid" -o lstart= 2>/dev/null || true)
    [ "$current_start" = "$expected_start" ] || { rm -f "$file"; return; }
    owns_executable "$pid" "$expected" || { rm -f "$file"; return; }
    for child in $(pgrep -P "$pid" 2>/dev/null || true); do
      for grandchild in $(pgrep -P "$child" 2>/dev/null || true); do
        kill -9 "$grandchild" 2>/dev/null || true
      done
      kill -9 "$child" 2>/dev/null || true
    done
    kill -9 "$pid" 2>/dev/null || true
    rm -f "$file"
  fi
}
stop_pid_file "$SIMS_DATA_DIR/.sims-frontend.pid" "$ROOT/node/bin/node"
stop_pid_file "$SIMS_DATA_DIR/.sims-backend.pid" "$ROOT/backend/sims-backend"
if has_process "$ROOT/backend/sims-backend" || has_process "$ROOT/node/bin/node"; then
  printf '%s\\n' 'SIMS process did not stop; SQLite checkpoint skipped.' >&2
  exit 1
fi
"$ROOT/backend/sims-backend" --checkpoint
rm -f "$start_lock/owner"
rmdir "$start_lock" 2>/dev/null || true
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
    validate_sqlite_runtime(args.target)
    if args.channel != "development" and args.signing_status != "signed" and not args.stage_only:
        raise ValueError("RC and stable packages require signing before finalisation")
    package_dir = args.output / package_name(args.version, args.target, args.channel)
    if args.output.exists() and any(args.output.iterdir()):
        raise FileExistsError(f"output directory must be empty: {args.output}")
    args.output.mkdir(parents=True, exist_ok=True)
    package_dir.mkdir()
    executable = build_backend(repo_root, package_dir, args.target, getattr(args, "console", False))
    validate_packaged_migrations(
        executable, package_dir, source_migration_head(repo_root), args.target
    )
    build_frontend(repo_root, package_dir, args.version, args.source_sha)
    write_frontend_log_wrapper(package_dir)
    copy_tree(repo_root / "apps/kiosk", package_dir / "kiosk")
    shutil.copyfile(repo_root / "packaging/desktop/Readme.txt", package_dir / "Readme.txt")
    extract_node(download_node(args.target, args.node_cache), args.target, package_dir / "node")
    write_package_metadata(
        package_dir,
        args.source_sha,
        args.version,
        args.target,
        args.channel,
        getattr(args, "include_docs", False),
    )
    write_launchers(package_dir, args.target)
    write_state_config_template(package_dir)
    if getattr(args, "include_docs", False):
        copy_tree(repo_root / "packaging/desktop", package_dir / "docs")
        # Readme.txt already sits at the package root for operators.
        (package_dir / "docs" / "Readme.txt").unlink()
    validate_package_layout(package_dir, args.target, getattr(args, "include_docs", False))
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
