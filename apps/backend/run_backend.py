"""Packaged entry point: prepare application data, migrate, then serve."""

import os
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

if getattr(sys, "frozen", False):
    os.environ.setdefault("APP_ENV", "development")
    os.environ.setdefault("PUBLIC_APP_ORIGIN", "http://localhost:3000")
    os.environ.setdefault("ALLOWED_ORIGINS", "http://localhost:3000")

from app.core.config import LOCAL_DIR, MEDIA_DIR, settings
from app.main import app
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
    environment.setdefault("HOSTNAME", "127.0.0.1")
    environment.setdefault("PORT", "3000")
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


if __name__ == "__main__":
    prepare_data_directories()
    if settings.APP_ENV == "development":
        print_startup_diagnostics()

    run_migrations()
    frontend_process = start_frontend()
    try:
        uvicorn.run(app, host=settings.BIND_HOST, port=settings.BIND_PORT)
    finally:
        stop_frontend(frontend_process)
