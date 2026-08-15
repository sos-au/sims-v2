from pathlib import Path
import sys

from alembic import command
from alembic.config import Config


def get_alembic_directory() -> Path:
    """Return the Alembic directory for source or PyInstaller execution."""

    if getattr(sys, "frozen", False):
        # PyInstaller --onefile extracts bundled files here.
        if getattr(sys, "frozen", False):
            meipass = Path(sys._MEIPASS)

            print("=" * 60)
            print("PYINSTALLER ALEMBIC DIAGNOSTICS")
            print("MEIPASS:", meipass)
            print("MEIPASS exists:", meipass.exists())

            app_dir = meipass / "app"
            alembic_dir = app_dir / "alembic"

            print("app directory:", app_dir)
            print("app exists:", app_dir.exists())

            print("alembic directory:", alembic_dir)
            print("alembic exists:", alembic_dir.exists())

            if app_dir.exists():
                print("Contents of app:")
                for item in app_dir.iterdir():
                    print("  ", item)

            if alembic_dir.exists():
                print("Contents of alembic:")
                for item in alembic_dir.iterdir():
                    print("  ", item)

            print("=" * 60)

            return alembic_dir

    # Development/source execution.
    return Path(__file__).resolve().parent / "app" / "alembic"


def run_migrations() -> None:
    """Upgrade the database to the latest Alembic revision."""

    try:
        alembic_dir = get_alembic_directory()
        print("=" * 60)
        print("DATABASE MIGRATION")
        print("=" * 60)
        print("Alembic directory:", alembic_dir)
        print("Alembic exists   :", alembic_dir.exists())

        if not alembic_dir.exists():
            raise RuntimeError(f"Alembic directory not found: {alembic_dir}")

        config = Config()

        # Tell Alembic where the migration scripts are.
        config.set_main_option(
            "script_location",
            str(alembic_dir),
        )

        print("Running: alembic upgrade head")

        command.upgrade(config, "head")

        print("Database migration completed.")
        print("=" * 60)
    except Exception as e:
        print("=" * 60)
        print("DATABASE MIGRATION FAILED")
        print("=" * 60)
        print(str(e))
        print("=" * 60)
        raise
