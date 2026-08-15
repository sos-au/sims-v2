"""Packaged entry point: prepare application data, migrate, then serve."""

import sys

import uvicorn

from app.core.config import LOCAL_DIR, UPLOADS_DIR, settings
from app.main import app
from migration_runner import run_migrations


def prepare_data_directories() -> None:
    """Created here, not on import, so importing settings has no side effects."""
    LOCAL_DIR.mkdir(parents=True, exist_ok=True)
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)


def print_startup_diagnostics() -> None:
    print("=" * 60)
    print("SIMS STARTUP DIAGNOSTICS")
    print("=" * 60)
    print("Running frozen       :", getattr(sys, "frozen", False))
    print("Executable           :", sys.executable)
    print("Database URL         :", settings.DB_URL)
    print("Database directory   :", LOCAL_DIR)
    print("Uploads directory    :", UPLOADS_DIR)
    print("APP_ENV              :", settings.APP_ENV)
    print("=" * 60)


if __name__ == "__main__":
    prepare_data_directories()
    if settings.APP_ENV == "development":
        print_startup_diagnostics()

    run_migrations()

    uvicorn.run(app, host="127.0.0.1", port=8000)
