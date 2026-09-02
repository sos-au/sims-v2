"""Storage backend interface.

A tiny, uniform contract over a blob store so the rest of the app never cares
whether bytes live on local disk (laptop deployments) or in Azure Blob / S3
(cloud). Keys are server-generated paths like
``{entity_id}/{document_type}/{file_uuid}.jpg`` — never user-controlled.

Serving model: callers fetch through the app (a `/files/{id}` route streams
`open(key)`), which works identically for every backend and keeps access under
our control. `url()` exists so a cloud backend can later hand out a direct /
signed URL as an optimization; it returns ``None`` when no direct URL applies
(e.g. local disk) and the caller should serve through the app instead.
"""

from __future__ import annotations

from typing import BinaryIO, Iterator, Protocol, runtime_checkable


@runtime_checkable
class Storage(Protocol):
    """Blob storage contract. Implementations: LocalDiskStorage, AzureBlobStorage."""

    def save(self, key: str, data: bytes, content_type: str) -> None:
        """Write ``data`` at ``key`` (overwriting). ``content_type`` is metadata."""
        ...

    def open(self, key: str) -> BinaryIO:
        """Open ``key`` for reading. Raises FileNotFoundError if absent."""
        ...

    def open_bounded(self, key: str, max_bytes: int) -> BinaryIO:
        """Open at most ``max_bytes + 1`` bytes for bounded validation reads."""
        ...

    def delete(self, key: str) -> None:
        """Delete ``key``. Idempotent — a missing key is not an error."""
        ...

    def move(self, source_key: str, destination_key: str) -> None:
        """Move a blob without exposing its contents to application memory."""
        ...

    def exists(self, key: str) -> bool:
        """True if ``key`` exists."""
        ...

    def list(self, prefix: str = "") -> Iterator[str]:
        """Yield every key under ``prefix`` (for reconciliation / GC)."""
        ...

    def url(self, key: str) -> str | None:
        """A direct/signed URL for ``key``, or None if the caller must proxy."""
        ...
