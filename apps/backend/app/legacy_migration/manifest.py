"""Safe, deterministic manifests for files associated with a legacy source."""

from __future__ import annotations

import hashlib
import os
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


def _checked_file(root: Path, relative_path: str | Path) -> Path:
    relative = _relative_path(relative_path)
    candidate = root.joinpath(*relative.parts)
    try:
        candidate_stat = candidate.lstat()
    except OSError as error:
        raise SourceError(f"media file does not exist: {relative.as_posix()}") from error
    if os.path.islink(candidate):
        raise SourceError(f"media symlink is not allowed: {relative.as_posix()}")
    if not candidate.is_file():
        raise SourceError(f"media path is not a regular file: {relative.as_posix()}")
    resolved_root = root.resolve()
    resolved_candidate = candidate.resolve()
    try:
        resolved_candidate.relative_to(resolved_root)
    except ValueError as error:
        raise SourceError(f"media path escapes the supplied root: {relative.as_posix()}") from error
    if candidate_stat.st_size < 0:
        raise SourceError("media file has an invalid size")
    return candidate


def hash_media_file(root: Path, relative_path: str | Path, *, chunk_size: int = 1_048_576) -> MediaManifestEntry:
    """Hash one regular file without following symlinks."""
    if chunk_size < 1:
        raise ValueError("chunk_size must be positive")
    root = _checked_root(root)
    relative = _relative_path(relative_path)
    candidate = _checked_file(root, relative)
    before = candidate.stat()
    digest = hashlib.sha256()
    size = 0
    try:
        with candidate.open("rb", buffering=0) as media_file:
            while chunk := media_file.read(chunk_size):
                size += len(chunk)
                digest.update(chunk)
    except OSError as error:
        raise SourceError(f"cannot read media file: {relative.as_posix()}") from error
    after = candidate.stat()
    if before.st_size != after.st_size or before.st_mtime_ns != after.st_mtime_ns or size != before.st_size:
        raise SourceError(f"media file changed while it was being hashed: {relative.as_posix()}")
    return MediaManifestEntry(relative.as_posix(), digest.hexdigest(), size)


def _walk_files(root: Path) -> Iterator[tuple[Path, str]]:
    """Walk with directory handles and reject every symlink encountered."""
    try:
        entries = sorted(os.scandir(root), key=lambda entry: entry.name)
    except OSError as error:
        raise SourceError(f"cannot list media root: {root}") from error
    for entry in entries:
        relative = Path(entry.name)
        if entry.is_symlink():
            raise SourceError(f"media symlink is not allowed: {relative.as_posix()}")
        if entry.is_dir(follow_symlinks=False):
            for child, child_relative in _walk_files(root / entry.name):
                yield child, f"{entry.name}/{child_relative}"
        elif entry.is_file(follow_symlinks=False):
            yield Path(entry.path), relative.as_posix()
        else:
            raise SourceError(f"unsupported media directory entry: {relative.as_posix()}")


def build_media_manifest(root: Path, *, chunk_size: int = 1_048_576, max_files: int | None = None) -> tuple[MediaManifestEntry, ...]:
    """Return a sorted manifest while hashing each file in bounded chunks."""
    if max_files is not None and max_files < 1:
        raise ValueError("max_files must be positive when supplied")
    root = _checked_root(root)
    entries: list[MediaManifestEntry] = []
    for _path, relative in _walk_files(root):
        if max_files is not None and len(entries) >= max_files:
            raise SourceError(f"media file count exceeds maximum ({max_files})")
        entries.append(hash_media_file(root, relative, chunk_size=chunk_size))
    return tuple(sorted(entries, key=lambda item: item.relative_path))


def media_manifest_digest(entries: tuple[MediaManifestEntry, ...] | list[MediaManifestEntry]) -> str:
    """Use the Task 2 canonical media digest for manifest entries."""
    return canonical_media_manifest_digest(tuple((entry.relative_path, entry.sha256, entry.size) for entry in entries))


def media_manifest(root: Path, *, config: SourceConfig | None = None, max_files: int | None = None) -> tuple[MediaManifestEntry, ...]:
    """Build a media manifest using source hashing limits."""
    config = config or SourceConfig()
    return build_media_manifest(root, chunk_size=config.hash_chunk_size, max_files=max_files)


__all__ = ["MediaManifestEntry", "hash_media_file", "build_media_manifest", "media_manifest_digest", "media_manifest"]
