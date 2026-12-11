"""Packaged entry point: prepare application data, migrate, then serve."""

import argparse
import logging
import os
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from subprocess import Popen
from typing import BinaryIO

import uvicorn
from pydantic import ValidationError

from app.core.file_lock import lock_nowait, unlock
from app.core.log_setup import configure_logging as configure_root_logging
from app.core.paths import DATA_DIR

logger = logging.getLogger(__name__)
_LOG_PATH: Path | None = None
MAX_FRONTEND_LOG_BYTES = 10 * 1024 * 1024
FRONTEND_LOG_RETENTION_BYTES = MAX_FRONTEND_LOG_BYTES // 2


def configure_logging(data_dir: Path, level: str = "INFO") -> Path:
    """Write runtime logs to stable data storage and stream them when available."""
    global _LOG_PATH
    log_dir = data_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "sims-backend.log"
    if _LOG_PATH == log_path:
        logging.getLogger().setLevel(level)
        return log_path
    configure_root_logging(level, log_path)
    _LOG_PATH = log_path
    return log_path


@contextmanager
def instance_lock(data_dir: Path) -> Iterator[None]:
    lock_path = data_dir / ".instance.lock"
    handle = lock_path.open("a+")
    try:
        lock_nowait(handle)
    except (BlockingIOError, OSError) as exc:
        handle.close()
        raise RuntimeError("another SIMS instance is already using this data directory") from exc
    try:
        yield
    finally:
        unlock(handle)
        handle.close()


def prepare_frozen_startup() -> AbstractContextManager[None]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    configure_logging(DATA_DIR)
    lock = instance_lock(DATA_DIR)
    lock.__enter__()
    # Listen on every interface so other computers can use a server install.
    # Traffic is unencrypted unless a reverse proxy terminates HTTPS (Decision 039).
    os.environ["BIND_HOST"] = "0.0.0.0"
    os.environ.setdefault("BIND_PORT", "8000")
    os.environ.setdefault("APP_ENV", "development")
    # PUBLIC_APP_ORIGIN and ALLOWED_ORIGINS are left unset: an environment value
    # would override the state's sims-config.env. Settings supplies the
    # single-PC http://localhost:3000 defaults.
    return lock


startup_lock = None
if getattr(sys, "frozen", False):
    try:
        startup_lock = prepare_frozen_startup()
    except Exception:
        configure_logging(DATA_DIR)
        logger.exception("Frozen startup preparation failed")
        # The Windows package shows this error in a dialog. A hand-run --backup or
        # --restore has no other sign that it failed.
        raise

from sqlalchemy.engine import make_url  # noqa: E402

try:
    from app.core.config import LOCAL_DIR, settings  # noqa: E402
except ValidationError as error:
    # The package has no console, so the log file is the only place to say why.
    # The error text is not logged as is: it repeats the input values, which
    # can hold secrets.
    reasons = "\n".join(
        f"{'.'.join(str(part) for part in item['loc']) or 'settings'}: {item['msg']}"
        for item in error.errors(include_input=False, include_url=False)
    )
    logger.error(
        "SIMS cannot start because a setting is not valid. "
        "Set a valid value in backend\\sims-config.env in the SIMS package folder, "
        "or in .env in the data folder if you set it there, "
        "then start SIMS again. "
        "If you only comment out the line, SIMS can keep the old copy in the data folder. "
        "If a Windows environment variable has the same name as the setting, "
        "change or remove it: it overrides both files."
        "\n%s",
        reasons,
    )
    # The Windows package shows an exception that reaches it in a dialog, which can
    # hold input values and keeps the backend open until someone closes it. The log
    # already holds the detail.
    raise SystemExit(1) from None
from app.core.database import SERVER_CONCURRENCY_LIMIT  # noqa: E402
from app.main import app  # noqa: E402
from desktop_backup import (  # noqa: E402
    checkpoint_database,
    create_verified_backup,
    restore_verified_backup,
)
from migration_runner import run_migrations  # noqa: E402


def prepare_data_directories() -> None:
    """Created here, not on import, so importing settings has no side effects."""
    LOCAL_DIR.mkdir(parents=True, exist_ok=True)
    settings.local_storage_root.mkdir(parents=True, exist_ok=True)


def safe_database_url(value: str) -> str:
    try:
        return make_url(value).render_as_string(hide_password=True)
    except ValueError:
        return "[invalid database URL]"


def write_cli_output(value: str) -> None:
    payload = f"{value}\n".encode()
    try:
        os.write(1, payload)
    except OSError:
        logger.info("%s", value)


def write_sqlite_version(value: str) -> None:
    output_path = os.getenv("SIMS_SQLITE_VERSION_OUTPUT")
    if output_path:
        Path(output_path).write_text(f"{value}\n", encoding="utf-8")
        return
    write_cli_output(value)


def print_startup_diagnostics() -> None:
    logger.info("SIMS startup diagnostics")
    logger.info("Running frozen: %s", getattr(sys, "frozen", False))
    logger.info("Executable: %s", sys.executable)
    logger.info("Database URL: %s", safe_database_url(settings.DB_URL))
    logger.info("Database directory: %s", LOCAL_DIR)
    logger.info("Media directory: %s", settings.local_storage_root)
    logger.info("APP_ENV: %s", settings.APP_ENV)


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
    logger.error("Frontend did not become ready at %s", url)


def relay_frontend_log(stream: BinaryIO, log_path: Path) -> None:
    try:
        for chunk in iter(lambda: stream.read(64 * 1024), b""):
            with log_path.open("ab") as output:
                output.write(chunk)
            if log_path.stat().st_size > MAX_FRONTEND_LOG_BYTES:
                content = log_path.read_bytes()
                log_path.write_bytes(content[-FRONTEND_LOG_RETENTION_BYTES:])
    finally:
        stream.close()


def start_frontend() -> tuple[Popen[bytes], threading.Thread] | None:
    paths = packaged_frontend()
    if paths is None:
        return None
    node, server = paths
    environment = os.environ.copy()
    environment["HOSTNAME"] = "0.0.0.0"
    frontend_port = environment.get("SIMS_FRONTEND_PORT", "3000")
    environment["PORT"] = frontend_port
    log_path = DATA_DIR / "logs" / "frontend.log"
    process = Popen(
        [str(node), str(server)],
        cwd=server.parent,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    if process.stdout is None:
        process.kill()
        raise RuntimeError("failed to capture packaged frontend output")
    log_thread = threading.Thread(
        target=relay_frontend_log,
        args=(process.stdout, log_path),
        daemon=True,
    )
    log_thread.start()
    threading.Thread(
        target=open_frontend_when_ready,
        args=(f"http://localhost:{frontend_port}",),
        daemon=True,
    ).start()
    logger.info("Started packaged frontend on port %s", frontend_port)
    return process, log_thread


def stop_frontend(process: tuple[Popen[bytes], threading.Thread] | None) -> None:
    if process is None:
        return
    frontend_process, log_thread = process
    if frontend_process.poll() is None:
        frontend_process.terminate()
        try:
            frontend_process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            frontend_process.kill()
            frontend_process.wait(timeout=10)
    log_thread.join(timeout=1)


def local_database_path() -> Path:
    database = make_url(settings.DB_URL).database
    if not database or not settings.DB_URL.startswith("sqlite:///"):
        raise RuntimeError("desktop maintenance commands require a file-backed SQLite database")
    return Path(database).expanduser()


def maintenance_command() -> bool:
    parser = argparse.ArgumentParser()
    operations = parser.add_mutually_exclusive_group()
    operations.add_argument("--backup", action="store_true")
    operations.add_argument("--restore", type=Path)
    operations.add_argument("--migrate", action="store_true")
    operations.add_argument("--checkpoint", action="store_true")
    operations.add_argument("--sqlite-version", action="store_true")
    args = parser.parse_args()
    if args.sqlite_version:
        write_sqlite_version(sqlite3.sqlite_version)
        return True
    if args.migrate:
        run_migrations()
        logger.info("Migration check completed successfully")
        return True
    if args.checkpoint:
        database = local_database_path()
        if database.is_file():
            checkpoint_database(database)
            logger.info("SQLite checkpoint and integrity check completed successfully")
        else:
            logger.info("SQLite checkpoint skipped; database does not exist yet")
        return True
    if not args.backup and args.restore is None:
        return False
    database = local_database_path()
    media_dir = settings.local_storage_root
    if args.backup:
        backup = create_verified_backup(database, media_dir, DATA_DIR / "backups")
        if backup is None:
            raise RuntimeError("no local SQLite database exists to back up")
        logger.info("Verified backup: %s", backup)
        return True
    restore_verified_backup(args.restore.resolve(), database, media_dir)
    logger.info("Restored verified backup: %s", args.restore)
    return True


def start_runtime() -> None:
    configure_logging(DATA_DIR, settings.LOG_LEVEL)
    if maintenance_command():
        raise SystemExit(0)
    if settings.APP_ENV == "development":
        print_startup_diagnostics()

    run_migrations()
    frontend_process = None
    if os.environ.get("SIMS_FRONTEND_MANAGED") == "1":
        logger.info("Frontend is managed by package launcher")
    else:
        frontend_process = start_frontend()
    try:
        uvicorn.run(
            app,
            host=settings.BIND_HOST,
            port=settings.BIND_PORT,
            log_config=None,
            access_log=False,
            limit_concurrency=SERVER_CONCURRENCY_LIMIT,
        )
    finally:
        stop_frontend(frontend_process)


def main() -> None:
    prepare_data_directories()
    if startup_lock is None:
        with instance_lock(DATA_DIR):
            start_runtime()
    else:
        try:
            start_runtime()
        finally:
            startup_lock.__exit__(None, None, None)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        configure_logging(DATA_DIR)
        logger.exception("SIMS startup failed")
        # The Windows package shows this error in a dialog. A hand-run --backup or
        # --restore has no other sign that it failed.
        raise
