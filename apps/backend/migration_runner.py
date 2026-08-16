"""Run Alembic from source or from a PyInstaller bundle."""

import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy.engine import make_url

from app.core.config import settings
from app.core.paths import DATA_DIR
from app.core.sqlite import is_sqlite_url
from desktop_backup import create_verified_backup, restore_verified_backup


def get_alembic_directory() -> Path:
    """Return the Alembic directory for source or PyInstaller execution."""
    if getattr(sys, "frozen", False):
        # PyInstaller --onefile extracts bundled files under _MEIPASS.
        extraction_dir = Path(getattr(sys, "_MEIPASS", ""))
        return extraction_dir / "app" / "alembic"
    return Path(__file__).resolve().parent / "app" / "alembic"


def run_migrations() -> None:
    """Upgrade the database to the latest Alembic revision."""
    if getattr(sys, "frozen", False) and not is_sqlite_url(settings.DB_URL):
        raise RuntimeError("packaged desktop runtime requires a file-backed SQLite database")
    alembic_dir = get_alembic_directory()
    if not alembic_dir.exists():
        raise RuntimeError(f"Alembic directory not found: {alembic_dir}")

    backup = None
    if is_sqlite_url(settings.DB_URL):
        database = make_url(settings.DB_URL).database
        if database:
            backup = create_verified_backup(
                Path(database).expanduser(),
                settings.local_storage_root,
                DATA_DIR / "backups",
                DATA_DIR / ".secret-key",
            )
            if backup:
                print(f"Verified pre-migration backup: {backup}")

    config = Config()
    config.set_main_option("script_location", str(alembic_dir))
    try:
        command.upgrade(config, "head")
    except Exception:
        if backup:
            restore_verified_backup(
                backup,
                Path(database),
                settings.local_storage_root,
                DATA_DIR / ".secret-key",
            )
            print(f"Migration failed; restored verified backup: {backup}")
        raise
