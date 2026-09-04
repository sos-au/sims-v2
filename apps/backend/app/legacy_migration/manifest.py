"""Safe, deterministic manifests for files associated with a legacy source."""

from __future__ import annotations

import hashlib
import os
import stat
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Iterator

from app.legacy_migration.source import SourceConfig, SourceError
from app.legacy_migration.types import canonical_media_manifest_digest


@dataclass(frozen=True, slots=True)
class MediaManifestEntry:
    relative_path: str
    sha256: str
    size: int


def _relative_path(value: str | Path) -> PurePosixPath:
    raw = os.fspath(value)
    if "\x00" in raw:
        raise SourceError("media path contains NUL byte")
    path = PurePosixPath(raw.replace("\\", "/"))
    if path.parts and (path.parts[0].endswith(":") or path.parts[0] == "~"):
        raise SourceError(f"media path must be relative to the supplied root: {raw!r}")
    if path.is_absolute() or any(part == ".." for part in path.parts):
        raise SourceError(f"media path escapes the supplied root: {raw!r}")
    if not path.parts or path == PurePosixPath("."):
        raise SourceError("media path must name a file")
    return path


def _checked_root(root: Path) -> Path:
    root = Path(root)
    try:
        root_stat = root.lstat()
    except OSError as error:
        raise SourceError(f"media root does not exist: {root}") from error
    if not root.is_dir() or os.path.islink(root):
        raise SourceError("media root must be a real directory, not a symlink")
    if not root_stat:
        raise SourceError("media root could not be checked")
    return root

def _stable_media_stat(info: os.stat_result) -> tuple[int, int, int, int, int, int]:
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)

def _open_relative_file(root: Path, relative: PurePosixPath) -> int:
    directory_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    file_flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    root_descriptor: int | None = None
    current_descriptor: int | None = None
    try:
        root_descriptor = os.open(root, directory_flags)
        current_descriptor = root_descriptor
        for component in relative.parts[:-1]:
            next_descriptor = os.open(component, directory_flags, dir_fd=current_descriptor)
            if current_descriptor != root_descriptor:
                os.close(current_descriptor)
            current_descriptor = next_descriptor
        return os.open(relative.parts[-1], file_flags, dir_fd=current_descriptor)
    except OSError as error:
        raise SourceError(f"media path cannot be opened safely: {relative.as_posix()}") from error
    finally:
        if current_descriptor is not None and current_descriptor != root_descriptor:
            os.close(current_descriptor)
        if root_descriptor is not None:
            os.close(root_descriptor)


def hash_media_file(root: Path, relative_path: str | Path, *, chunk_size: int = 1_048_576) -> MediaManifestEntry:
    """Hash one regular file without following symlinks."""
    if chunk_size < 1:
        raise ValueError("chunk_size must be positive")
    root = _checked_root(root)
    relative = _relative_path(relative_path)
    descriptor = _open_relative_file(root, relative)
    reopened_descriptor: int | None = None
    try:
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode):
            raise SourceError(f"media path is not a regular file: {relative.as_posix()}")
        digest = hashlib.sha256()
        size = 0
        with os.fdopen(os.dup(descriptor), "rb", buffering=0) as media_file:
            while chunk := media_file.read(chunk_size):
                size += len(chunk)
                digest.update(chunk)
        after = os.fstat(descriptor)
        reopened_descriptor = _open_relative_file(root, relative)
        reopened = os.fstat(reopened_descriptor)
    except OSError as error:
        raise SourceError(f"cannot read media file: {relative.as_posix()}") from error
    finally:
        if reopened_descriptor is not None:
            os.close(reopened_descriptor)
        os.close(descriptor)
    if _stable_media_stat(before) != _stable_media_stat(after) or _stable_media_stat(after) != _stable_media_stat(reopened) or size != before.st_size:
        raise SourceError(f"media file changed while it was being hashed: {relative.as_posix()}")
    return MediaManifestEntry(relative.as_posix(), digest.hexdigest(), size)


def _hash_directory_entry(directory_descriptor: int, name: str, relative: str, chunk_size: int) -> MediaManifestEntry:
    file_flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    descriptor: int | None = None
    reopened_descriptor: int | None = None
    try:
        descriptor = os.open(name, file_flags, dir_fd=directory_descriptor)
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode):
            raise SourceError(f"media path is not a regular file: {relative}")
        digest = hashlib.sha256()
        size = 0
        with os.fdopen(os.dup(descriptor), "rb", buffering=0) as media_file:
            while chunk := media_file.read(chunk_size):
                size += len(chunk)
                digest.update(chunk)
        after = os.fstat(descriptor)
        reopened_descriptor = os.open(name, file_flags, dir_fd=directory_descriptor)
        reopened = os.fstat(reopened_descriptor)
    except OSError as error:
        raise SourceError(f"cannot read media file: {relative}") from error
    finally:
        if reopened_descriptor is not None:
            os.close(reopened_descriptor)
        if descriptor is not None:
            os.close(descriptor)
    if _stable_media_stat(before) != _stable_media_stat(after) or _stable_media_stat(after) != _stable_media_stat(reopened) or size != before.st_size:
        raise SourceError(f"media file changed while it was being hashed: {relative}")
    return MediaManifestEntry(relative, digest.hexdigest(), size)


def _walk_directory(directory_descriptor: int, prefix: str, chunk_size: int) -> Iterator[MediaManifestEntry]:
    try:
        entries = sorted(os.scandir(directory_descriptor), key=lambda entry: entry.name)
    except OSError as error:
        raise SourceError("cannot list media directory") from error
    for entry in entries:
        relative = f"{prefix}/{entry.name}" if prefix else entry.name
        if entry.is_symlink():
            raise SourceError(f"media symlink is not allowed: {relative}")
        if entry.is_dir(follow_symlinks=False):
            child_descriptor: int | None = None
            try:
                expected = entry.stat(follow_symlinks=False)
                child_descriptor = os.open(
                    entry.name,
                    os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0),
                    dir_fd=directory_descriptor,
                )
                actual = os.fstat(child_descriptor)
            except OSError as error:
                if child_descriptor is not None:
                    os.close(child_descriptor)
                raise SourceError(f"media directory changed while it was being scanned: {relative}") from error
            if (expected.st_dev, expected.st_ino, expected.st_mode) != (actual.st_dev, actual.st_ino, actual.st_mode):
                os.close(child_descriptor)
                raise SourceError(f"media directory changed while it was being scanned: {relative}")
            try:
                yield from _walk_directory(child_descriptor, relative, chunk_size)
            finally:
                os.close(child_descriptor)
        elif entry.is_file(follow_symlinks=False):
            yield _hash_directory_entry(directory_descriptor, entry.name, relative, chunk_size)
        else:
            raise SourceError(f"unsupported media directory entry: {relative}")


def _walk_files(root: Path, *, chunk_size: int = 1_048_576) -> Iterator[MediaManifestEntry]:
    """Walk pinned directory descriptors and reject directory swaps."""
    root = _checked_root(root)
    try:
        descriptor = os.open(
            root,
            os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0),
        )
    except OSError as error:
        raise SourceError(f"cannot open media root: {root}") from error
    try:
        yield from _walk_directory(descriptor, "", chunk_size)
    finally:
        os.close(descriptor)


def build_media_manifest(root: Path, *, chunk_size: int = 1_048_576, max_files: int | None = None) -> tuple[MediaManifestEntry, ...]:
    """Return a sorted manifest while hashing each file in bounded chunks."""
    if chunk_size < 1:
        raise ValueError("chunk_size must be positive")
    if max_files is not None and max_files < 1:
        raise ValueError("max_files must be positive when supplied")
    entries: list[MediaManifestEntry] = []
    for entry in _walk_files(root, chunk_size=chunk_size):
        if max_files is not None and len(entries) >= max_files:
            raise SourceError(f"media file count exceeds maximum ({max_files})")
        entries.append(entry)
    return tuple(sorted(entries, key=lambda item: item.relative_path))


def media_manifest_digest(entries: tuple[MediaManifestEntry, ...] | list[MediaManifestEntry]) -> str:
    """Use the Task 2 canonical media digest for manifest entries."""
    return canonical_media_manifest_digest(tuple((entry.relative_path, entry.sha256, entry.size) for entry in entries))


def media_manifest(root: Path, *, config: SourceConfig | None = None, max_files: int | None = None) -> tuple[MediaManifestEntry, ...]:
    """Build a media manifest using source hashing limits."""
    config = config or SourceConfig()
    return build_media_manifest(root, chunk_size=config.hash_chunk_size, max_files=max_files)


__all__ = ["MediaManifestEntry", "hash_media_file", "build_media_manifest", "media_manifest_digest", "media_manifest"]
