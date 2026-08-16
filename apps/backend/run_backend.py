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
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from subprocess import Popen

import uvicorn

from app.core.paths import DATA_DIR


def _is_strong_secret(value: str) -> bool:
    return len(value) >= 32 and len(set(value)) >= 16 and value not in {"change-me", "test-only"}


@contextmanager
def instance_lock(data_dir: Path) -> Iterator[None]:
    lock_path = data_dir / ".instance.lock"
    handle = lock_path.open("a+")
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            handle.write("0")
            handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (BlockingIOError, OSError) as exc:
        handle.close()
        raise RuntimeError("another SIMS instance is already using this data directory") from exc
    try:
        yield
    finally:
        if os.name == "nt":
            import msvcrt

            try:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()


startup_lock = None
if getattr(sys, "frozen", False):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    startup_lock = instance_lock(DATA_DIR)
    startup_lock.__enter__()
    os.environ["BIND_HOST"] = "127.0.0.1"
    os.environ.setdefault("BIND_PORT", "8000")
    os.environ.setdefault("APP_ENV", "development")
    frontend_port = os.environ.get("SIMS_FRONTEND_PORT", "3000")
    os.environ.setdefault("PUBLIC_APP_ORIGIN", f"http://localhost:{frontend_port}")
    os.environ.setdefault("ALLOWED_ORIGINS", f"http://localhost:{frontend_port}")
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
    if not _is_strong_secret(os.environ["SECRET_KEY"].strip()):
        raise RuntimeError(
            "SIMS secret key is missing or too weak; replace .secret-key before starting"
        )

from sqlalchemy.engine import make_url  # noqa: E402

from app.core.config import LOCAL_DIR, settings  # noqa: E402
from app.main import app  # noqa: E402
from desktop_backup import (  # noqa: E402
    create_verified_backup,
    migrate_legacy_data,
    restore_verified_backup,
)
from migration_runner import run_migrations  # noqa: E402


def prepare_data_directories() -> None:
    """Created here, not on import, so importing settings has no side effects."""
    LOCAL_DIR.mkdir(parents=True, exist_ok=True)
    settings.local_storage_root.mkdir(parents=True, exist_ok=True)


def print_startup_diagnostics() -> None:
    print("=" * 60)
    print("SIMS STARTUP DIAGNOSTICS")
    print("=" * 60)
    print("Running frozen       :", getattr(sys, "frozen", False))
    print("Executable           :", sys.executable)
    print("Database URL         :", settings.DB_URL)
    print("Database directory   :", LOCAL_DIR)
    print("Media directory      :", settings.local_storage_root)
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


def prepare_secret(data_dir: Path) -> None:
    secret_file = data_dir / ".secret-key"
    secret = os.environ.get("SECRET_KEY", "").strip()
    if not secret:
        if not secret_file.is_file():
            secret = secrets.token_urlsafe(48)
            secret_file.write_text(secret + "\n", encoding="utf-8")
            try:
                secret_file.chmod(0o600)
            except OSError:
                pass
        else:
            secret = secret_file.read_text(encoding="utf-8").strip()
    if not _is_strong_secret(secret):
        raise RuntimeError(
            "SIMS secret key is missing or too weak; replace .secret-key before starting"
        )
    os.environ["SECRET_KEY"] = secret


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
    frontend_port = environment.get("SIMS_FRONTEND_PORT", "3000")
    environment["PORT"] = frontend_port
    process = Popen([str(node), str(server)], cwd=server.parent, env=environment)
    threading.Thread(
        target=open_frontend_when_ready,
        args=(f"http://localhost:{frontend_port}",),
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
    media_dir = settings.local_storage_root
    if args.backup:
        backup = create_verified_backup(
            database, media_dir, DATA_DIR / "backups", DATA_DIR / ".secret-key"
        )
        if backup is None:
            raise RuntimeError("no local SQLite database exists to back up")
        print(f"Verified backup: {backup}")
        return True
    restore_verified_backup(args.restore.resolve(), database, media_dir, DATA_DIR / ".secret-key")
    print(f"Restored verified backup: {args.restore}")
    return True


def start_runtime() -> None:
    if getattr(sys, "frozen", False):
        prepare_secret(DATA_DIR)
    if maintenance_command():
        raise SystemExit(0)
    if getattr(sys, "frozen", False):
        legacy_root = Path(os.environ.get("SIMS_LEGACY_DATA_DIR", packaged_root()))
        migrated_backup = migrate_legacy_data(
            legacy_root,
            DATA_DIR,
            settings.local_storage_root,
            local_database_path(),
        )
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


if __name__ == "__main__":
    prepare_data_directories()
    if startup_lock is None:
        with instance_lock(DATA_DIR):
            start_runtime()
    else:
        try:
            start_runtime()
        finally:
            startup_lock.__exit__(None, None, None)
