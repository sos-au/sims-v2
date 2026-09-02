"""Local-disk storage backend — for laptop / single-host deployments.

Files live under a configured root; the blob key is the relative path. Keys are
server-generated, but we still resolve-and-confine every path under the root as
a defensive guard against traversal.
"""

from __future__ import annotations

import io
import os
from pathlib import Path
from typing import BinaryIO, Iterator


class LocalDiskStorage:
    def __init__(self, root: str) -> None:
        self._root = Path(root).expanduser().resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        # Confine to root — reject anything that escapes (defensive; keys are
        # server-generated UUID paths, never user input).
        p = (self._root / key).resolve()
        if not (p == self._root or self._root in p.parents):
            raise ValueError(f"Illegal storage key escapes root: {key!r}")
        return p

    def save(self, key: str, data: bytes, content_type: str) -> None:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        # Write to a temp file then atomically rename, so a reader never sees a
        # half-written blob.
        tmp = p.with_suffix(p.suffix + ".tmp")
        try:
            with open(tmp, "wb") as fh:
                fh.write(data)
            os.replace(tmp, p)
        except Exception:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise

    def open(self, key: str) -> BinaryIO:
        return open(self._path(key), "rb")

    def open_bounded(self, key: str, max_bytes: int) -> BinaryIO:
        output = io.BytesIO()
        with open(self._path(key), "rb") as source:
            remaining = max_bytes + 1
            while remaining:
                chunk = source.read(min(64 * 1024, remaining))
                if not chunk:
                    break
                output.write(chunk)
                remaining -= len(chunk)
        output.seek(0)
        return output

    def delete(self, key: str) -> None:
        try:
            self._path(key).unlink()
        except FileNotFoundError:
            pass

    def move(self, source_key: str, destination_key: str) -> None:
        source = self._path(source_key)
        destination = self._path(destination_key)
        destination.parent.mkdir(parents=True, exist_ok=True)
        os.replace(source, destination)

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def list(self, prefix: str = "") -> Iterator[str]:
        base = self._path(prefix) if prefix else self._root
        if not base.exists():
            return
        for dirpath, _dirs, files in os.walk(self._root if not prefix else base):
            for name in files:
                if name.endswith(".tmp"):
                    continue
                full = Path(dirpath) / name
                yield str(full.relative_to(self._root))

    def url(self, key: str) -> str | None:
        # No direct URL for local disk — the app serves these through /files/{id}.
        return None

    def __repr__(self) -> str:  # pragma: no cover
        return f"LocalDiskStorage(root={self._root})"
