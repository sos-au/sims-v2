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
ENV_FILE = DATA_DIR / ".env" if FROZEN else APP_DIR / ".env"
LOCAL_DIR = DATA_DIR
MEDIA_DIR = DATA_DIR / "media" if FROZEN else APP_DIR / "uploads"
UPLOADS_DIR = MEDIA_DIR
