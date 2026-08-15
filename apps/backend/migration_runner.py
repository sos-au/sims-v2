"""Run Alembic from source or from a PyInstaller bundle."""

import sys
from pathlib import Path

from alembic import command
from alembic.config import Config


def get_alembic_directory() -> Path:
    """Return the Alembic directory for source or PyInstaller execution."""
    if getattr(sys, "frozen", False):
        # PyInstaller --onefile extracts bundled files under _MEIPASS.
        return Path(sys._MEIPASS) / "app" / "alembic"
    return Path(__file__).resolve().parent / "app" / "alembic"


def run_migrations() -> None:
    """Upgrade the database to the latest Alembic revision."""
    alembic_dir = get_alembic_directory()
    if not alembic_dir.exists():
        raise RuntimeError(f"Alembic directory not found: {alembic_dir}")

    config = Config()
    config.set_main_option("script_location", str(alembic_dir))
    command.upgrade(config, "head")
