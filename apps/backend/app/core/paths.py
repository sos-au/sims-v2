"""Stable application and data paths for source and frozen runtimes."""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from pathlib import Path

APP_NAME = "SIMS"


def resolve_data_dir(
    *,
    app_dir: Path,
    environ: Mapping[str, str],
    frozen: bool,
    platform: str,
    home: Path,
) -> Path:
    override = environ.get("SIMS_DATA_DIR", "").strip()
    if override:
        path = Path(override).expanduser()
        if not path.is_absolute():
            raise ValueError("SIMS_DATA_DIR must be an absolute path")
        return path

    if not frozen:
        return app_dir / ".local"

    if platform == "win32":
        root = Path(environ.get("LOCALAPPDATA", home / "AppData" / "Local"))
    elif platform == "darwin":
        root = home / "Library" / "Application Support"
    else:
        root = Path(environ.get("XDG_DATA_HOME", home / ".local" / "share"))
    return root / APP_NAME


def resolve_env_files(*, app_dir: Path, data_dir: Path, frozen: bool) -> tuple[Path, ...]:
    """Dotenv files in load order; a later file overrides an earlier one."""
    if not frozen:
        return (app_dir / ".env",)
    # The launcher copies a state's sims-config.env from beside the executable
    # into the data directory on every start, so it survives an app upgrade
    # that replaces the package. A local .env stays the operator's override.
    return (data_dir / "sims-config.env", data_dir / ".env")


def application_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


APP_DIR = application_dir()
FROZEN = getattr(sys, "frozen", False)
DATA_DIR = resolve_data_dir(
    app_dir=APP_DIR,
    environ=os.environ,
    frozen=FROZEN,
    platform=sys.platform,
    home=Path.home(),
)
ENV_FILES = resolve_env_files(app_dir=APP_DIR, data_dir=DATA_DIR, frozen=FROZEN)
LOCAL_DIR = DATA_DIR
MEDIA_DIR = DATA_DIR / "media"
UPLOADS_DIR = MEDIA_DIR
