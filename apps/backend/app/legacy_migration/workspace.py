"""Creation of fresh, restrictive migration run directories."""

from __future__ import annotations

import os
import stat
from pathlib import Path

from app.legacy_migration.source import SourceError


def _safe_name(name: str) -> str:
    if not name or name in {".", ".."} or "/" in name or "\\" in name or "\x00" in name:
        raise ValueError("workspace name must be a single safe path component")
    return name


def _directory_flags() -> int:
    return os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)


def _open_root(root: Path, *, create: bool) -> int:
    root = Path(root)
    if create and not root.exists():
        try:
            root.mkdir(mode=0o700, parents=True, exist_ok=False)
        except FileExistsError:
            pass
        except OSError as error:
            raise SourceError(f"cannot create workspace root: {root}") from error
    try:
        descriptor = os.open(root, _directory_flags())
        info = os.fstat(descriptor)
        if not stat.S_ISDIR(info.st_mode):
            os.close(descriptor)
            raise SourceError("workspace root must be a real directory, not a symlink")
        os.fchmod(descriptor, 0o700)
        return descriptor
    except SourceError:
        raise
    except OSError as error:
        raise SourceError(f"workspace root must be a real directory: {root}") from error


def create_run_directory(root: Path, run_name: str = "run") -> Path:
    """Create one new mode-0700 run directory without following symlinks."""
    root = Path(root)
    name = _safe_name(run_name)
    root_descriptor = _open_root(root, create=True)
    try:
        try:
            os.mkdir(name, 0o700, dir_fd=root_descriptor)
        except FileExistsError as error:
            raise SourceError(f"run directory target already exists: {root / name}") from error
        except OSError as error:
            raise SourceError(f"cannot create run directory: {root / name}") from error
        try:
            target_descriptor = os.open(name, _directory_flags(), dir_fd=root_descriptor)
            info = os.fstat(target_descriptor)
            if not stat.S_ISDIR(info.st_mode):
                raise SourceError("created run directory is not a real directory")
            os.fchmod(target_descriptor, 0o700)
            os.close(target_descriptor)
        except SourceError:
            raise
        except OSError as error:
            raise SourceError(f"cannot verify run directory: {root / name}") from error
    finally:
        os.close(root_descriptor)
    return root / name


def create_run_file(run_directory: Path, name: str, *, mode: int = 0o600) -> Path:
    """Create a new run file and refuse symlinked or pre-existing targets."""
    if mode & 0o077:
        raise ValueError("run files must not be group/world accessible")
    run_directory = Path(run_directory)
    safe_name = _safe_name(name)
    directory_descriptor = _open_root(run_directory, create=False)
    try:
        try:
            descriptor = os.open(
                safe_name,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
                mode,
                dir_fd=directory_descriptor,
            )
        except FileExistsError as error:
            raise SourceError(f"run file target already exists: {run_directory / safe_name}") from error
        except OSError as error:
            raise SourceError(f"cannot create run file: {run_directory / safe_name}") from error
        try:
            os.fchmod(descriptor, mode)
        finally:
            os.close(descriptor)
    finally:
        os.close(directory_descriptor)
    return run_directory / safe_name


create_run_workspace = create_run_directory


__all__ = ["create_run_directory", "create_run_workspace", "create_run_file"]
