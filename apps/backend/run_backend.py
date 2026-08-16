"""Packaged entry point: prepare application data, migrate, then serve."""

import argparse
import os
import secrets
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from subprocess import Popen

import uvicorn

from app.core.paths import DATA_DIR

if getattr(sys, "frozen", False):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    os.environ["BIND_HOST"] = "127.0.0.1"
    os.environ["BIND_PORT"] = "8000"
    os.environ.setdefault("APP_ENV", "development")
    os.environ.setdefault("PUBLIC_APP_ORIGIN", "http://localhost:3000")
    os.environ.setdefault("ALLOWED_ORIGINS", "http://localhost:3000")
    secret_file = DATA_DIR / ".secret-key"
    if not os.environ.get("SECRET_KEY"):
        if secret_file.is_file():
            secret = secret_file.read_text(encoding="utf-8").strip()
        else:
            secret = secrets.token_urlsafe(48)
            secret_file.write_text(secret + "\n", encoding="utf-8")
            try:
                secret_file.chmod(0o600)
            except OSError:
                pass
        os.environ["SECRET_KEY"] = secret

from sqlalchemy.engine import make_url

from app.core.config import LOCAL_DIR, MEDIA_DIR, settings
from app.main import app
from desktop_backup import create_verified_backup, migrate_legacy_data, restore_verified_backup
from migration_runner import run_migrations


def prepare_data_directories() -> None:
    """Created here, not on import, so importing settings has no side effects."""
    LOCAL_DIR.mkdir(parents=True, exist_ok=True)
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)


def print_startup_diagnostics() -> None:
    print("=" * 60)
    print("SIMS STARTUP DIAGNOSTICS")
    print("=" * 60)
    print("Running frozen       :", getattr(sys, "frozen", False))
    print("Executable           :", sys.executable)
    print("Database URL         :", settings.DB_URL)
    print("Database directory   :", LOCAL_DIR)
    print("Media directory      :", MEDIA_DIR)
    print("APP_ENV              :", settings.APP_ENV)
    print("=" * 60)


def packaged_frontend() -> tuple[Path, Path] | None:
    if not getattr(sys, "frozen", False):
        return None
    executable_dir = Path(sys.executable).resolve().parent
    package_dir = executable_dir.parent if executable_dir.name == "backend" else executable_dir
    node_name = "node.exe" if os.name == "nt" else "node"
    node_relative = node_name if os.name == "nt" else Path("bin") / node_name
    node = package_dir / "node" / node_relative
    server = package_dir / "frontend" / "server.js"
    return (node, server) if node.is_file() and server.is_file() else None


def open_frontend_when_ready(url: str) -> None:
    for _ in range(60):
        try:
            with urllib.request.urlopen(url, timeout=1):
                webbrowser.open(url)
                return
        except OSError, urllib.error.URLError:
            time.sleep(0.5)


def start_frontend() -> Popen[bytes] | None:
    paths = packaged_frontend()
    if paths is None:
        return None
    node, server = paths
    environment = os.environ.copy()
    environment["HOSTNAME"] = "127.0.0.1"
    environment["PORT"] = "3000"
    process = Popen([str(node), str(server)], cwd=server.parent, env=environment)
    threading.Thread(
        target=open_frontend_when_ready,
        args=("http://localhost:3000",),
        daemon=True,
    ).start()
    return process


def stop_frontend(process: Popen[bytes] | None) -> None:
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()


def packaged_root() -> Path:
    executable_dir = Path(sys.executable).resolve().parent
    return executable_dir.parent if executable_dir.name == "backend" else executable_dir


def local_database_path() -> Path:
    database = make_url(settings.DB_URL).database
    if not database or not settings.DB_URL.startswith("sqlite:///"):
        raise RuntimeError("desktop maintenance commands require a file-backed SQLite database")
    return Path(database).expanduser()


def maintenance_command() -> bool:
    parser = argparse.ArgumentParser()
    parser.add_argument("--backup", action="store_true")
    parser.add_argument("--restore", type=Path)
    args = parser.parse_args()
    if not args.backup and args.restore is None:
        return False
    database = local_database_path()
    if args.backup:
        backup = create_verified_backup(database, MEDIA_DIR, DATA_DIR / "backups")
        if backup is None:
            raise RuntimeError("no local SQLite database exists to back up")
        print(f"Verified backup: {backup}")
        return True
    restore_verified_backup(args.restore.resolve(), database, MEDIA_DIR)
    print(f"Restored verified backup: {args.restore}")
    return True


if __name__ == "__main__":
    prepare_data_directories()
    if maintenance_command():
        raise SystemExit(0)
    if getattr(sys, "frozen", False):
        legacy_root = Path(os.environ.get("SIMS_LEGACY_DATA_DIR", packaged_root()))
        migrated_backup = migrate_legacy_data(legacy_root, DATA_DIR, MEDIA_DIR)
        if migrated_backup:
            print(f"Migrated verified legacy data backup: {migrated_backup}")
    if settings.APP_ENV == "development":
        print_startup_diagnostics()

    run_migrations()
    frontend_process = start_frontend()
    try:
        uvicorn.run(app, host=settings.BIND_HOST, port=settings.BIND_PORT)
    finally:
        stop_frontend(frontend_process)
