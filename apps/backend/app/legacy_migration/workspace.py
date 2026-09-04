"""Creation of fresh, restrictive migration run directories."""

from __future__ import annotations

import os
from pathlib import Path

from app.legacy_migration.source import SourceError


def _ensure_directory(path: Path, *, create: bool) -> None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        if not create:
            raise SourceError(f"workspace root does not exist: {path}")
        path.mkdir(mode=0o700, parents=True, exist_ok=False)
        info = path.lstat()
    except OSError as error:
        raise SourceError(f"cannot inspect workspace root: {path}") from error
    if os.path.islink(path) or not path.is_dir() or not info:
        raise SourceError("workspace root must be a real directory, not a symlink")
    try:
        path.chmod(0o700)
    except OSError as error:
        raise SourceError(f"cannot set restrictive workspace permissions: {path}") from error


def _safe_name(name: str) -> str:
    if not name or name in {".", ".."} or "/" in name or "\\" in name or "\x00" in name:
        raise ValueError("workspace name must be a single safe path component")
    return name


def create_run_directory(root: Path, run_name: str = "run") -> Path:
    """Create one new mode-0700 run directory without following symlinks."""
    root = Path(root)
    _ensure_directory(root, create=True)
    target = root / _safe_name(run_name)
    try:
        target.mkdir(mode=0o700, exist_ok=False)
    except FileExistsError as error:
        raise SourceError(f"run directory target already exists: {target}") from error
    except OSError as error:
        raise SourceError(f"cannot create run directory: {target}") from error
    try:
        if target.is_symlink() or not target.is_dir():
            raise SourceError("created run directory is not a real directory")
        target.chmod(0o700)
    except OSError as error:
        raise SourceError(f"cannot verify run directory: {target}") from error
    return target


def create_run_file(run_directory: Path, name: str, *, mode: int = 0o600) -> Path:
    """Create a new run file and refuse symlinked or pre-existing targets."""
    if mode & 0o077:
        raise ValueError("run files must not be group/world accessible")
    run_directory = Path(run_directory)
    _ensure_directory(run_directory, create=False)
    target = run_directory / _safe_name(name)
    try:
        descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    except FileExistsError as error:
        raise SourceError(f"run file target already exists: {target}") from error
    except OSError as error:
        raise SourceError(f"cannot create run file: {target}") from error
    os.close(descriptor)
    try:
        target.chmod(mode)
    except OSError as error:
        raise SourceError(f"cannot set run file permissions: {target}") from error
    return target


# The longer name makes call sites self-documenting while retaining one implementation.
create_run_workspace = create_run_directory


__all__ = ["create_run_directory", "create_run_workspace", "create_run_file"]
