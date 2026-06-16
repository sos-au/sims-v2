"""Storage backend selection.

`get_storage()` returns the configured Storage implementation (cached). Swap
backends with the STORAGE_BACKEND setting (local|azure|s3) — nothing else in the
app changes.
"""

from __future__ import annotations

from functools import lru_cache

from app.core.config import settings
from app.storage.base import Storage


@lru_cache(maxsize=1)
def get_storage() -> Storage:
    backend = (settings.STORAGE_BACKEND or "local").lower()
    if backend == "local":
        from app.storage.local import LocalDiskStorage

        return LocalDiskStorage(settings.STORAGE_LOCAL_ROOT)
    if backend == "azure":
        from app.storage.azure import AzureBlobStorage

        return AzureBlobStorage(
            settings.AZURE_STORAGE_CONNECTION_STRING,
            settings.AZURE_STORAGE_CONTAINER,
        )
    if backend == "s3":
        raise NotImplementedError(
            "S3 backend not implemented yet — add app/storage/s3.py (boto3) behind "
            "the same Storage interface and wire it here."
        )
    raise ValueError(f"Unknown STORAGE_BACKEND: {settings.STORAGE_BACKEND!r}")


__all__ = ["Storage", "get_storage"]
