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


def _identity(info: os.stat_result) -> tuple[int, int, int]:
    return info.st_dev, info.st_ino, info.st_mode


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


def _reopen_directory(path: Path) -> tuple[int, os.stat_result]:
    descriptor: int | None = None
    try:
        descriptor = os.open(path, _directory_flags())
        return descriptor, os.fstat(descriptor)
    except OSError as error:
        if descriptor is not None:
            os.close(descriptor)
        raise SourceError(f"workspace path changed before it was returned: {path}") from error


def create_run_directory(root: Path, run_name: str = "run") -> Path:
    """Create one new mode-0700 run directory without following symlinks."""
    root = Path(root)
    name = _safe_name(run_name)
    root_descriptor = _open_root(root, create=True)
    target_descriptor: int | None = None
    returned_root: int | None = None
    returned_target: int | None = None
    try:
        root_identity = _identity(os.fstat(root_descriptor))
        try:
            os.mkdir(name, 0o700, dir_fd=root_descriptor)
        except FileExistsError as error:
            raise SourceError(f"run directory target already exists: {root / name}") from error
        except OSError as error:
            raise SourceError(f"cannot create run directory: {root / name}") from error
        try:
            target_descriptor = os.open(name, _directory_flags(), dir_fd=root_descriptor)
            if not stat.S_ISDIR(os.fstat(target_descriptor).st_mode):
                raise SourceError("created run directory is not a real directory")
            os.fchmod(target_descriptor, 0o700)
            target_identity = _identity(os.fstat(target_descriptor))
            returned_root, returned_root_stat = _reopen_directory(root)
            returned_target, returned_target_stat = _reopen_directory(root / name)
            if root_identity != _identity(returned_root_stat) or target_identity != _identity(
                returned_target_stat
            ):
                raise SourceError("workspace path changed before it was returned")
        except SourceError:
            raise
        except OSError as error:
            raise SourceError(f"cannot verify run directory: {root / name}") from error
    finally:
        for descriptor in (returned_target, returned_root, target_descriptor, root_descriptor):
            if descriptor is not None:
                os.close(descriptor)
    return root / name


def create_run_file(run_directory: Path, name: str, *, mode: int = 0o600) -> Path:
    """Create a new run file and refuse symlinked or pre-existing targets."""
    if mode & 0o077 or not mode & 0o400:
        raise ValueError("run files must be owner-readable and not group/world accessible")
    run_directory = Path(run_directory)
    safe_name = _safe_name(name)
    directory_descriptor = _open_root(run_directory, create=False)
    descriptor: int | None = None
    returned_directory: int | None = None
    returned_file: int | None = None
    try:
        directory_identity = _identity(os.fstat(directory_descriptor))
        try:
            descriptor = os.open(
                safe_name,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
                mode,
                dir_fd=directory_descriptor,
            )
        except FileExistsError as error:
            raise SourceError(
                f"run file target already exists: {run_directory / safe_name}"
            ) from error
        except OSError as error:
            raise SourceError(f"cannot create run file: {run_directory / safe_name}") from error
        os.fchmod(descriptor, mode)
        file_identity = _identity(os.fstat(descriptor))
        returned_directory, returned_directory_stat = _reopen_directory(run_directory)
        try:
            returned_file = os.open(
                run_directory / safe_name, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
            )
            returned_file_stat = os.fstat(returned_file)
        except OSError as error:
            raise SourceError(
                f"workspace path changed before it was returned: {run_directory / safe_name}"
            ) from error
        if directory_identity != _identity(returned_directory_stat) or file_identity != _identity(
            returned_file_stat
        ):
            raise SourceError("workspace path changed before it was returned")
    finally:
        for current in (returned_file, returned_directory, descriptor, directory_descriptor):
            if current is not None:
                os.close(current)
    return run_directory / safe_name


create_run_workspace = create_run_directory


__all__ = ["create_run_directory", "create_run_workspace", "create_run_file"]
