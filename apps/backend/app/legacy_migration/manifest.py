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

DEFAULT_MAX_MEDIA_BYTES = 100 * 1024 * 1024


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
    return (
        info.st_dev,
        info.st_ino,
        info.st_mode,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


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


def hash_media_file(
    root: Path, relative_path: str | Path, *, chunk_size: int = 1_048_576
) -> MediaManifestEntry:
    """Hash one regular file without following symlinks."""
    if chunk_size < 1:
        raise ValueError("chunk_size must be positive")
    root = _checked_root(root)
    relative = _relative_path(relative_path)
    descriptor = _open_relative_file(root, relative)
    reopened_descriptor: int | None = None
    digest = hashlib.sha256()
    size = 0
    try:
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode):
            raise SourceError(f"media path is not a regular file: {relative.as_posix()}")
        if before.st_size > DEFAULT_MAX_MEDIA_BYTES:
            raise SourceError(
                f"media file exceeds the configured size bound: {relative.as_posix()}"
            )
        with os.fdopen(os.dup(descriptor), "rb", buffering=0) as media_file:
            while chunk := media_file.read(chunk_size):
                size += len(chunk)
                if size > DEFAULT_MAX_MEDIA_BYTES:
                    raise SourceError(
                        f"media file exceeds the configured size bound: {relative.as_posix()}"
                    )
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
    if (
        _stable_media_stat(before) != _stable_media_stat(after)
        or _stable_media_stat(after) != _stable_media_stat(reopened)
        or size != before.st_size
    ):
        raise SourceError(f"media file changed while it was being hashed: {relative.as_posix()}")
    return MediaManifestEntry(relative.as_posix(), digest.hexdigest(), size)


def _hash_directory_entry(
    directory_descriptor: int, name: str, relative: str, chunk_size: int
) -> tuple[MediaManifestEntry, tuple[int, int, int, int, int, int]]:
    file_flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    descriptor: int | None = None
    reopened_descriptor: int | None = None
    try:
        descriptor = os.open(name, file_flags, dir_fd=directory_descriptor)
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode):
            raise SourceError(f"media path is not a regular file: {relative}")
        if before.st_size > DEFAULT_MAX_MEDIA_BYTES:
            raise SourceError(f"media file exceeds the configured size bound: {relative}")
        digest = hashlib.sha256()
        size = 0
        with os.fdopen(os.dup(descriptor), "rb", buffering=0) as media_file:
            while chunk := media_file.read(chunk_size):
                size += len(chunk)
                if size > DEFAULT_MAX_MEDIA_BYTES:
                    raise SourceError(f"media file exceeds the configured size bound: {relative}")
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
    if (
        _stable_media_stat(before) != _stable_media_stat(after)
        or _stable_media_stat(after) != _stable_media_stat(reopened)
        or size != before.st_size
    ):
        raise SourceError(f"media file changed while it was being hashed: {relative}")
    return MediaManifestEntry(relative, digest.hexdigest(), size), _stable_media_stat(after)


DEFAULT_MAX_ENTRIES = 100_000
DEFAULT_MAX_DEPTH = 128


def _entry_stat(entry: os.DirEntry[str]) -> tuple[int, int, int]:
    info = entry.stat(follow_symlinks=False)
    return info.st_dev, info.st_ino, info.st_mode


def _walk_directory(
    directory_descriptor: int,
    prefix: str,
    chunk_size: int,
    entry_budget: list[int],
    max_entries: int,
    depth: int,
    max_depth: int,
    file_evidence: list[tuple[str, tuple[int, int, int, int, int, int]]],
    directory_evidence: list[tuple[str, tuple[int, int, int, int, int, int]]],
    parent_descriptor: int | None = None,
    parent_name: str | None = None,
) -> Iterator[MediaManifestEntry]:
    if depth > max_depth:
        raise SourceError(f"media directory depth exceeds maximum: {prefix or '.'}")
    directory_before = _stable_media_stat(os.fstat(directory_descriptor))
    directory_evidence.append((prefix, directory_before))
    try:
        with os.scandir(directory_descriptor) as scanner:
            entries: list[os.DirEntry[str]] = []
            for entry in scanner:
                entry_budget[0] += 1
                if entry_budget[0] > max_entries:
                    raise SourceError(f"media entry count exceeds maximum ({max_entries})")
                entries.append(entry)
            entries.sort(key=lambda item: item.name)
    except OSError as error:
        raise SourceError("cannot list media directory") from error
    for entry in entries:
        relative = f"{prefix}/{entry.name}" if prefix else entry.name
        if entry.is_symlink():
            raise SourceError(f"media symlink is not allowed: {relative}")
        if entry.is_dir(follow_symlinks=False):
            child_descriptor: int | None = None
            try:
                expected = _entry_stat(entry)
                child_descriptor = os.open(
                    entry.name,
                    os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0),
                    dir_fd=directory_descriptor,
                )
                actual = os.fstat(child_descriptor)
            except OSError as error:
                if child_descriptor is not None:
                    os.close(child_descriptor)
                raise SourceError(
                    f"media directory changed while it was being scanned: {relative}"
                ) from error
            if expected != (actual.st_dev, actual.st_ino, actual.st_mode):
                os.close(child_descriptor)
                raise SourceError(f"media directory changed while it was being scanned: {relative}")
            child_before = _stable_media_stat(actual)
            try:
                yield from _walk_directory(
                    child_descriptor,
                    relative,
                    chunk_size,
                    entry_budget,
                    max_entries,
                    depth + 1,
                    max_depth,
                    file_evidence,
                    directory_evidence,
                    directory_descriptor,
                    entry.name,
                )
                child_after = _stable_media_stat(os.fstat(child_descriptor))
                reopened_descriptor = os.open(
                    entry.name,
                    os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0),
                    dir_fd=directory_descriptor,
                )
                try:
                    reopened = _stable_media_stat(os.fstat(reopened_descriptor))
                finally:
                    os.close(reopened_descriptor)
                if child_before != child_after or child_after != reopened:
                    raise SourceError(
                        f"media directory changed while it was being scanned: {relative}"
                    )
            except OSError as error:
                raise SourceError(
                    f"media directory changed while it was being scanned: {relative}"
                ) from error
            finally:
                os.close(child_descriptor)
        elif entry.is_file(follow_symlinks=False):
            manifest_entry, evidence = _hash_directory_entry(
                directory_descriptor, entry.name, relative, chunk_size
            )
            file_evidence.append((relative, evidence))
            yield manifest_entry
        else:
            raise SourceError(f"unsupported media directory entry: {relative}")
    directory_after = _stable_media_stat(os.fstat(directory_descriptor))
    if directory_before != directory_after:
        raise SourceError(f"media directory changed while it was being scanned: {prefix or '.'}")
    if parent_descriptor is not None and parent_name is not None:
        try:
            reopened_descriptor = os.open(
                parent_name,
                os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0),
                dir_fd=parent_descriptor,
            )
            try:
                reopened = _stable_media_stat(os.fstat(reopened_descriptor))
            finally:
                os.close(reopened_descriptor)
        except OSError as error:
            raise SourceError(
                f"media directory changed while it was being scanned: {prefix or '.'}"
            ) from error
        if directory_after != reopened:
            raise SourceError(
                f"media directory changed while it was being scanned: {prefix or '.'}"
            )


def _walk_files(
    root: Path,
    *,
    chunk_size: int = 1_048_576,
    max_entries: int = DEFAULT_MAX_ENTRIES,
    max_depth: int = DEFAULT_MAX_DEPTH,
) -> Iterator[MediaManifestEntry]:
    """Walk pinned directory descriptors and reject directory swaps."""
    if max_entries < 1 or max_depth < 0:
        raise ValueError("media entry and depth limits must be non-negative, with entries positive")
    root = _checked_root(root)
    try:
        descriptor = os.open(
            root,
            os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0),
        )
        root_before = _stable_media_stat(os.fstat(descriptor))
    except OSError as error:
        raise SourceError(f"cannot open media root: {root}") from error
    try:
        entry_budget = [0]
        file_evidence: list[tuple[str, tuple[int, int, int, int, int, int]]] = []
        directory_evidence: list[tuple[str, tuple[int, int, int, int, int, int]]] = [
            ("", root_before)
        ]
        yield from _walk_directory(
            descriptor,
            "",
            chunk_size,
            entry_budget,
            max_entries,
            0,
            max_depth,
            file_evidence,
            directory_evidence,
        )
        root_after = _stable_media_stat(os.fstat(descriptor))
        reopened_descriptor = os.open(
            root,
            os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0),
        )
        try:
            reopened = _stable_media_stat(os.fstat(reopened_descriptor))
        finally:
            os.close(reopened_descriptor)
        if root_before != root_after or root_after != reopened:
            raise SourceError("media root changed while it was being scanned")
        for relative, expected in file_evidence:
            file_descriptor = _open_relative_file(root, PurePosixPath(relative))
            try:
                actual = _stable_media_stat(os.fstat(file_descriptor))
            finally:
                os.close(file_descriptor)
            if actual != expected:
                raise SourceError(f"media file changed while it was being scanned: {relative}")
        for relative, expected in directory_evidence:
            if not relative:
                actual = root_after
            else:
                directory_descriptor = _open_relative_file(root, PurePosixPath(relative))
                try:
                    actual = _stable_media_stat(os.fstat(directory_descriptor))
                finally:
                    os.close(directory_descriptor)
            if actual != expected:
                raise SourceError(
                    f"media directory changed while it was being scanned: {relative or '.'}"
                )
    except OSError as error:
        raise SourceError(f"media root changed while it was being scanned: {root}") from error
    finally:
        os.close(descriptor)


def build_media_manifest(
    root: Path,
    *,
    chunk_size: int = 1_048_576,
    max_files: int | None = None,
    max_entries: int = DEFAULT_MAX_ENTRIES,
    max_depth: int = DEFAULT_MAX_DEPTH,
) -> tuple[MediaManifestEntry, ...]:
    """Return a sorted manifest while hashing each file in bounded chunks."""
    if chunk_size < 1:
        raise ValueError("chunk_size must be positive")
    if max_files is not None and max_files < 1:
        raise ValueError("max_files must be positive when supplied")
    if max_entries < 1 or max_depth < 0:
        raise ValueError("media entry and depth limits must be non-negative, with entries positive")
    entries: list[MediaManifestEntry] = []
    for entry in _walk_files(
        root, chunk_size=chunk_size, max_entries=max_entries, max_depth=max_depth
    ):
        if max_files is not None and len(entries) >= max_files:
            raise SourceError(f"media file count exceeds maximum ({max_files})")
        entries.append(entry)
    return tuple(sorted(entries, key=lambda item: item.relative_path))


def media_manifest_digest(
    entries: tuple[MediaManifestEntry, ...] | list[MediaManifestEntry],
) -> str:
    """Use the Task 2 canonical media digest for manifest entries."""
    return canonical_media_manifest_digest(
        tuple((entry.relative_path, entry.sha256, entry.size) for entry in entries)
    )


def media_manifest(
    root: Path, *, config: SourceConfig | None = None, max_files: int | None = None
) -> tuple[MediaManifestEntry, ...]:
    """Build a media manifest using source hashing limits."""
    config = config or SourceConfig()
    return build_media_manifest(root, chunk_size=config.hash_chunk_size, max_files=max_files)


__all__ = [
    "MediaManifestEntry",
    "hash_media_file",
    "build_media_manifest",
    "media_manifest_digest",
    "media_manifest",
]
