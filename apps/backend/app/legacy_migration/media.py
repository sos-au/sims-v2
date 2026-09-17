"""Bounded, symlink-safe copying of legacy evidence media."""

from __future__ import annotations

import hashlib
import io
import os
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Iterable

from PIL import Image

from app.services.headshots import normalise_headshot_bytes

DEFAULT_COPY_CHUNK_SIZE = 1024 * 1024
DEFAULT_MAX_MEDIA_BYTES = 100 * 1024 * 1024


class MediaCopyError(ValueError):
    """The source media cannot be safely copied or validated."""


@dataclass(frozen=True, slots=True)
class MediaCopyResult:
    relative_path: str
    sha256: str
    size: int
    destination: Path
    content_type: str | None = None
    reused: bool = False


@dataclass(frozen=True, slots=True)
class NormalisedMedia:
    data: bytes
    sha256: str
    size: int


def safe_media_path(value: str | os.PathLike[str]) -> PurePosixPath:
    """Return a normalised relative media path, rejecting unsafe references."""
    raw = os.fspath(value)
    if not isinstance(raw, str) or not raw or "\x00" in raw:
        raise MediaCopyError("media path must be a non-empty text value")
    normalised = raw.replace("\\", "/").strip()
    raw_parts = normalised.split("/")
    if any(part in {"", ".", ".."} for part in raw_parts):
        raise MediaCopyError("media path must be relative and normalised")
    if raw_parts[0] == "__unsafe__" or normalised.startswith("~") or ":" in raw_parts[0]:
        raise MediaCopyError("media path must be relative and normalised")
    path = PurePosixPath(normalised)
    if path.is_absolute() or not path.parts:
        raise MediaCopyError("media path must be relative and normalised")
    return path


def canonical_media_ledger_path(value: str | os.PathLike[str] | None) -> str | None:
    """Return one stable ledger path for valid, blank or unsafe references."""
    if value is None:
        return None
    if not isinstance(value, (str, os.PathLike)):
        raw = str(value)
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        return f"__unsafe__/{digest}"
    raw = os.fspath(value)
    if not isinstance(raw, str):
        digest = hashlib.sha256(str(raw).encode("utf-8")).hexdigest()
        return f"__unsafe__/{digest}"
    normalised = raw.replace("\\", "/").strip()
    if not normalised:
        return None
    try:
        return safe_media_path(normalised).as_posix()
    except MediaCopyError:
        digest = hashlib.sha256(normalised.encode("utf-8")).hexdigest()
        return f"__unsafe__/{digest}"


def validate_media_content(root: Path, relative: PurePosixPath) -> str:
    """Validate bounded signatures for known media extensions."""
    suffix = relative.suffix.lower()
    expected = {
        ".jpg": ("image/jpeg", (b"\xff\xd8\xff",)),
        ".jpeg": ("image/jpeg", (b"\xff\xd8\xff",)),
        ".png": ("image/png", (b"\x89PNG\r\n\x1a\n",)),
        ".gif": ("image/gif", (b"GIF87a", b"GIF89a")),
        ".webp": ("image/webp", (b"RIFF",)),
        ".pdf": ("application/pdf", (b"%PDF-",)),
        ".doc": ("application/msword", (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",)),
        ".docx": (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            (b"PK\x03\x04",),
        ),
    }.get(suffix)
    if expected is None:
        return "application/octet-stream"
    content_type, signatures = expected
    try:
        with (Path(root) / relative).open("rb") as media_file:
            prefix = media_file.read(16)
    except OSError as error:
        raise MediaCopyError(f"cannot read media content: {error}") from error
    if not any(prefix.startswith(signature) for signature in signatures):
        raise MediaCopyError(f"media content does not match {relative.name}")
    if suffix == ".webp" and prefix[8:12] != b"WEBP":
        raise MediaCopyError(f"media content does not match {relative.name}")
    return content_type


def _root(root: Path) -> Path:
    root = Path(root).expanduser().absolute()
    if not root.is_dir():
        raise MediaCopyError(f"media root is not a directory: {root}")
    return root


def _open_source(root: Path | int, relative: PurePosixPath) -> tuple[int, os.stat_result]:
    directory_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    file_flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    root_fd = os.dup(root) if isinstance(root, int) else os.open(root, directory_flags)
    current = root_fd
    try:
        for component in relative.parts[:-1]:
            child = os.open(component, directory_flags, dir_fd=current)
            if current != root_fd:
                os.close(current)
            current = child
        fd = os.open(relative.parts[-1], file_flags, dir_fd=current)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            os.close(fd)
            raise MediaCopyError("media reference is not a regular file")
        return fd, info
    except Exception:
        raise
    finally:
        os.close(current)
        if current != root_fd:
            os.close(root_fd)


def _safe_destination(root: Path, relative: PurePosixPath) -> Path:
    root = Path(root).expanduser().absolute()
    root.mkdir(parents=True, exist_ok=True)
    destination = root / relative
    resolved_root = root.resolve()
    resolved_destination = destination.resolve(strict=False)
    if resolved_destination != resolved_root and resolved_root not in resolved_destination.parents:
        raise MediaCopyError("destination path escapes the run-owned media root")
    return destination


def _copy_open_source(
    fd: int,
    destination: Path,
    *,
    chunk_size: int,
    max_bytes: int,
) -> tuple[str, int]:
    destination.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    size = 0
    temporary: Path | None = None
    try:
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{destination.name}.", dir=destination.parent
        )
        temporary = Path(temporary_name)
        with os.fdopen(descriptor, "wb") as output:
            while True:
                chunk = os.read(fd, min(chunk_size, max_bytes - size + 1))
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    raise MediaCopyError("media file exceeds the configured size bound")
                digest.update(chunk)
                output.write(chunk)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, destination)
        temporary = None
        return digest.hexdigest(), size
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _hash_existing(path: Path, *, chunk_size: int, max_bytes: int) -> tuple[str, int]:
    try:
        with path.open("rb") as stream:
            digest = hashlib.sha256()
            size = 0
            while True:
                chunk = stream.read(min(chunk_size, max_bytes - size + 1))
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    raise MediaCopyError("media file exceeds the configured size bound")
                digest.update(chunk)
            return digest.hexdigest(), size
    except OSError as error:
        raise MediaCopyError(f"cannot read destination media: {error}") from error


def normalise_media_file(
    source_root: Path,
    relative_path: str | os.PathLike[str],
    *,
    max_bytes: int = DEFAULT_MAX_MEDIA_BYTES,
) -> NormalisedMedia:
    """Read one source image safely and return canonical JPEG bytes."""
    if max_bytes < 1:
        raise ValueError("media size bound must be positive")
    relative = safe_media_path(relative_path)
    source = _root(source_root)
    try:
        fd, info = _open_source(source, relative)
        try:
            if info.st_size > max_bytes:
                raise MediaCopyError("media file exceeds the configured size bound")
            raw = bytearray()
            while True:
                chunk = os.read(fd, min(DEFAULT_COPY_CHUNK_SIZE, max_bytes - len(raw) + 1))
                if not chunk:
                    break
                raw.extend(chunk)
                if len(raw) > max_bytes:
                    raise MediaCopyError("media file exceeds the configured size bound")
        finally:
            os.close(fd)
    except (OSError, MediaCopyError) as error:
        if isinstance(error, MediaCopyError):
            raise
        raise MediaCopyError(f"cannot read source media: {error}") from error
    try:
        with Image.open(io.BytesIO(raw)) as image:
            allow_multiframe = image.format == "MPO"
        data = normalise_headshot_bytes(bytes(raw), allow_multiframe=allow_multiframe)
    except Exception as error:
        raise MediaCopyError(f"cannot process media content: {relative.name}") from error
    return NormalisedMedia(data, hashlib.sha256(data).hexdigest(), len(data))


def write_media_bytes(
    data: bytes,
    destination_root: Path,
    destination_relative_path: str | os.PathLike[str],
    *,
    expected_sha256: str | None = None,
    expected_size: int | None = None,
    max_bytes: int = DEFAULT_MAX_MEDIA_BYTES,
) -> MediaCopyResult:
    """Write transformed bytes atomically and verify the installed blob."""
    if max_bytes < 1:
        raise ValueError("media size bound must be positive")
    if len(data) > max_bytes:
        raise MediaCopyError("media file exceeds the configured size bound")
    if expected_size is not None and (expected_size < 0 or expected_size > max_bytes):
        raise MediaCopyError("expected media size is outside the configured bound")
    digest = hashlib.sha256(data).hexdigest()
    if expected_sha256 is not None and digest != expected_sha256:
        raise MediaCopyError("media digest does not match expected content")
    if expected_size is not None and len(data) != expected_size:
        raise MediaCopyError("media size does not match expected content")
    relative = safe_media_path(destination_relative_path)
    destination = _safe_destination(Path(destination_root), relative)
    if destination.exists() and not destination.is_symlink():
        existing_hash, existing_size = _hash_existing(
            destination,
            chunk_size=DEFAULT_COPY_CHUNK_SIZE,
            max_bytes=max_bytes,
        )
        if existing_hash == digest and existing_size == len(data):
            return MediaCopyResult(relative.as_posix(), digest, len(data), destination, reused=True)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{destination.name}.",
            dir=destination.parent,
        )
        temporary = Path(temporary_name)
        with os.fdopen(descriptor, "wb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, destination)
        temporary = None
    except OSError as error:
        raise MediaCopyError(f"cannot write destination media: {error}") from error
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    installed_hash, installed_size = _hash_existing(
        destination,
        chunk_size=DEFAULT_COPY_CHUNK_SIZE,
        max_bytes=max_bytes,
    )
    if installed_hash != digest or installed_size != len(data):
        destination.unlink(missing_ok=True)
        raise MediaCopyError("installed media failed post-write verification")
    return MediaCopyResult(relative.as_posix(), digest, len(data), destination)


def copy_media_file(
    source_root: Path,
    relative_path: str | os.PathLike[str],
    destination_root: Path,
    *,
    destination_relative_path: str | os.PathLike[str] | None = None,
    expected_sha256: str | None = None,
    expected_size: int | None = None,
    chunk_size: int = DEFAULT_COPY_CHUNK_SIZE,
    max_bytes: int = DEFAULT_MAX_MEDIA_BYTES,
) -> MediaCopyResult:
    """Copy one source file in bounded chunks, without following symlinks."""
    if chunk_size < 1 or max_bytes < 1:
        raise ValueError("copy bounds must be positive")
    relative = safe_media_path(relative_path)
    destination_relative = (
        relative
        if destination_relative_path is None
        else safe_media_path(destination_relative_path)
    )
    source = _root(source_root)
    destination = _safe_destination(Path(destination_root), destination_relative)
    if expected_size is not None and (expected_size < 0 or expected_size > max_bytes):
        raise MediaCopyError("expected media size is outside the configured bound")
    if destination.exists() and not destination.is_symlink():
        existing_hash, existing_size = _hash_existing(
            destination, chunk_size=chunk_size, max_bytes=max_bytes
        )
        if (expected_sha256 is None or existing_hash == expected_sha256) and (
            expected_size is None or existing_size == expected_size
        ):
            return MediaCopyResult(
                relative.as_posix(), existing_hash, existing_size, destination, reused=True
            )
    try:
        fd, info = _open_source(source, relative)
        try:
            if info.st_size > max_bytes:
                raise MediaCopyError("media file exceeds the configured size bound")
            digest, size = _copy_open_source(
                fd, destination, chunk_size=chunk_size, max_bytes=max_bytes
            )
        finally:
            os.close(fd)
    except (OSError, MediaCopyError) as error:
        destination.unlink(missing_ok=True)
        if isinstance(error, MediaCopyError):
            raise
        raise MediaCopyError(f"cannot read source media: {error}") from error
    if expected_size is not None and size != expected_size:
        destination.unlink(missing_ok=True)
        raise MediaCopyError("media size does not match the source manifest")
    if expected_sha256 is not None and digest != expected_sha256:
        destination.unlink(missing_ok=True)
        raise MediaCopyError("media digest does not match the source manifest")
    installed_hash, installed_size = _hash_existing(
        destination, chunk_size=chunk_size, max_bytes=max_bytes
    )
    if installed_hash != digest or installed_size != size:
        destination.unlink(missing_ok=True)
        raise MediaCopyError("installed media failed post-copy verification")
    return MediaCopyResult(relative.as_posix(), installed_hash, installed_size, destination)


def copy_referenced_media(
    source_root: Path,
    references: Iterable[tuple[str, str, int]],
    destination_root: Path,
    *,
    chunk_size: int = DEFAULT_COPY_CHUNK_SIZE,
    max_bytes: int = DEFAULT_MAX_MEDIA_BYTES,
) -> dict[str, MediaCopyResult]:
    """Copy references once by content digest and return each path's result."""
    results: dict[str, MediaCopyResult] = {}
    blobs = Path(destination_root) / "blobs"
    for relative_path, expected_sha256, expected_size in references:
        if relative_path in results:
            continue
        relative = safe_media_path(relative_path)
        if len(expected_sha256) != 64 or any(
            character not in "0123456789abcdef" for character in expected_sha256
        ):
            raise MediaCopyError("media digest must be a lowercase SHA-256 value")
        blob = blobs / expected_sha256[:2] / expected_sha256
        result = copy_media_file(
            source_root,
            relative,
            blobs,
            destination_relative_path=blob.relative_to(blobs),
            expected_sha256=expected_sha256,
            expected_size=expected_size,
            chunk_size=chunk_size,
            max_bytes=max_bytes,
        )
        results[relative.as_posix()] = MediaCopyResult(
            relative.as_posix(),
            result.sha256,
            result.size,
            result.destination,
            reused=result.reused,
        )
    return results


__all__ = [
    "DEFAULT_COPY_CHUNK_SIZE",
    "DEFAULT_MAX_MEDIA_BYTES",
    "MediaCopyError",
    "NormalisedMedia",
    "canonical_media_ledger_path",
    "validate_media_content",
    "MediaCopyResult",
    "normalise_media_file",
    "write_media_bytes",
    "copy_media_file",
    "copy_referenced_media",
    "safe_media_path",
]
