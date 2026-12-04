#!/usr/bin/env python3
"""Verify a QA SQLite fixture archive, manifest and publication envelope."""

from __future__ import annotations

import argparse
import hashlib
import json
import zipfile
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath

FORBIDDEN_SUFFIXES = ("-wal", "-shm", "-journal")
FORBIDDEN_PARTS = {"uploads", ".local", "__pycache__"}
MAX_COMPRESSED_BYTES = 20 * 1024 * 1024
MAX_EXPANDED_BYTES = 50 * 1024 * 1024
PUBLICATION_RETENTION = timedelta(days=1)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def validate_archive(archive_path: Path, manifest_bytes: bytes) -> bytes:
    if archive_path.stat().st_size > MAX_COMPRESSED_BYTES:
        raise RuntimeError("fixture archive exceeds 20 MiB compressed cap")
    with zipfile.ZipFile(archive_path) as archive:
        names = archive.namelist()
        if sorted(names) != ["build-manifest.json", "sims-qa.sqlite3"]:
            raise RuntimeError(f"unexpected archive entries: {names}")
        expanded_size = sum(info.file_size for info in archive.infolist())
        if expanded_size > MAX_EXPANDED_BYTES:
            raise RuntimeError("fixture archive exceeds 50 MiB expanded cap")
        for name in names:
            parts = PurePosixPath(name).parts
            if ".." in parts or PurePosixPath(name).is_absolute():
                raise RuntimeError(f"unsafe archive path: {name}")
            if any(part in FORBIDDEN_PARTS for part in parts):
                raise RuntimeError(f"forbidden archive path: {name}")
            if name.endswith(FORBIDDEN_SUFFIXES):
                raise RuntimeError(f"forbidden SQLite sidecar: {name}")
        archived_manifest = archive.read("build-manifest.json")
        if archived_manifest != manifest_bytes:
            raise RuntimeError("archive manifest does not match supplied manifest")
        return archive.read("sims-qa.sqlite3")


def verify(args: argparse.Namespace) -> None:
    manifest_bytes = args.manifest.read_bytes()
    manifest = json.loads(manifest_bytes)
    envelope = json.loads(args.publication_envelope.read_text())
    database_bytes = validate_archive(args.archive, manifest_bytes)

    if envelope["trust_class"] not in set(args.allow_trust_class):
        raise RuntimeError(f"trust class not allowed: {envelope['trust_class']}")
    if envelope["producer"] not in set(args.allow_producer):
        raise RuntimeError(f"producer not allowed: {envelope['producer']}")
    if envelope["archive_sha256"] != sha256_file(args.archive):
        raise RuntimeError("archive digest mismatch")
    if envelope["inner_manifest_sha256"] != sha256_bytes(manifest_bytes):
        raise RuntimeError("manifest digest mismatch")
    if manifest["database"]["sha256"] != sha256_bytes(database_bytes):
        raise RuntimeError("database digest mismatch")
    if envelope["tested_sha"] != manifest["tested_sha"]:
        raise RuntimeError("tested SHA mismatch")

    created_at = parse_time(envelope["created_at"])
    expires_at = parse_time(envelope["expires_at"])
    if expires_at - created_at != PUBLICATION_RETENTION:
        raise RuntimeError("publication expiry is not exactly one day")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("publication_envelope", type=Path)
    parser.add_argument(
        "--allow-trust-class",
        action="append",
        default=["TRUSTED-MAIN", "TRUSTED-RC"],
    )
    parser.add_argument("--allow-producer", action="append", default=["github-actions"])
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    verify(args)
    print(f"PASS: verified QA fixture archive {args.archive}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
