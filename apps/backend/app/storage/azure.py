"""Azure Blob storage backend — for cloud deployments.

The ``azure-storage-blob`` SDK is imported lazily inside ``__init__`` so this
module loads fine without the package installed (local-disk deployments never
instantiate this class). It's only required when STORAGE_BACKEND=azure.
"""

from __future__ import annotations

import io
import time
from typing import BinaryIO, Iterator


def _is_missing_blob_error(exc: Exception) -> bool:
    return getattr(exc, "status_code", None) == 404


class AzureBlobStorage:
    def __init__(self, connection_string: str, container: str) -> None:
        if not connection_string:
            raise ValueError("AZURE_STORAGE_CONNECTION_STRING is required for the azure backend")
        try:
            from azure.storage.blob import BlobServiceClient
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError(
                "azure-storage-blob is not installed but STORAGE_BACKEND=azure. "
                "Add it to the image (poetry add azure-storage-blob)."
            ) from exc

        self._svc = BlobServiceClient.from_connection_string(connection_string)
        self._container = container
        # Ensure the container exists (idempotent; ignore 'already exists').
        try:
            self._svc.create_container(container)
        except Exception:  # noqa: BLE001 — container may already exist
            pass

    def _blob(self, key: str):
        return self._svc.get_blob_client(container=self._container, blob=key)

    def save(self, key: str, data: bytes, content_type: str) -> None:
        from azure.storage.blob import ContentSettings

        self._blob(key).upload_blob(
            data,
            overwrite=True,
            content_settings=ContentSettings(content_type=content_type),
        )

    def open(self, key: str) -> BinaryIO:
        stream = self._blob(key).download_blob()
        return io.BytesIO(stream.readall())

    def open_bounded(self, key: str, max_bytes: int) -> BinaryIO:
        output = io.BytesIO()
        remaining = max_bytes + 1
        stream = self._blob(key).download_blob()
        for chunk in stream.chunks():
            output.write(chunk[:remaining])
            remaining -= min(len(chunk), remaining)
            if remaining == 0:
                break
        output.seek(0)
        return output

    def delete(self, key: str) -> None:
        try:
            self._blob(key).delete_blob()
        except Exception as exc:
            if not _is_missing_blob_error(exc):
                raise

    def move(self, source_key: str, destination_key: str) -> None:
        source = self._blob(source_key)
        destination = self._blob(destination_key)
        destination.start_copy_from_url(source.url)
        deadline = time.monotonic() + 30
        try:
            while True:
                copy = destination.get_blob_properties().copy
                status = str(getattr(copy, "status", "")).lower()
                if status == "success":
                    try:
                        source.delete_blob()
                    except Exception:
                        self.delete(destination_key)
                        raise
                    return
                if status in {"failed", "aborted"}:
                    raise RuntimeError(f"Azure blob copy failed with status {status}")
                if time.monotonic() >= deadline:
                    raise TimeoutError("Azure blob copy did not complete within 30 seconds")
                time.sleep(0.1)
        except Exception:
            self.delete(destination_key)
            raise

    def exists(self, key: str) -> bool:
        return self._blob(key).exists()

    def list(self, prefix: str = "") -> Iterator[str]:
        container = self._svc.get_container_client(self._container)
        for blob in container.list_blobs(name_starts_with=prefix or None):
            yield blob.name

    def url(self, key: str) -> str | None:
        # Could mint a short-lived SAS URL here later. For now serve through the
        # app (uniform with local disk + keeps access under our control).
        return None

    def __repr__(self) -> str:  # pragma: no cover
        return f"AzureBlobStorage(container={self._container})"
