"""File / attachment table — the source of truth for stored blobs.

The DB row is authoritative; the blob in the storage backend is derived. This
is what actually prevents orphans (a reconciliation job diffs blobs against
non-deleted rows). The storage key is server-generated:

    {entity_id}/{document_type}/{file.id}.{ext}

so a human never names a file (kills the manual-renaming problem) and every
file is addressable by its row id.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import Index, UniqueConstraint
from sqlmodel import Field

from app.core.time import UTCDateTime
from app.models.base import AuditBase


class File(AuditBase, table=True):
    __tablename__ = "file"
    __table_args__ = (
        Index("ix_file_entity", "entity_type", "entity_id", "document_type"),
        Index("ix_file_source_variant", "source_file_id", "variant"),
        UniqueConstraint("source_file_id", "variant", name="uq_file_source_variant"),
    )

    # What this file is attached to (e.g. entity_type="sevadar", document_type="profile_photo").
    # Lookups are always by (entity_type, entity_id, document_type) together, so the
    # composite index in __table_args__ covers them — no per-column indexes needed.
    entity_type: str = Field(max_length=40, nullable=False)
    entity_id: str = Field(max_length=36, nullable=False)
    document_type: str = Field(max_length=40, nullable=False)

    # Where the bytes live in the storage backend + how to serve them.
    storage_key: str = Field(max_length=500, nullable=False)
    original_filename: Optional[str] = Field(default=None, max_length=255)
    content_type: str = Field(max_length=100, nullable=False)
    size_bytes: int = Field(default=0, nullable=False)
    checksum: Optional[str] = Field(default=None, max_length=64)  # sha256 hex of stored bytes

    # Headshot variants retain immutable provenance back to canonical master.
    variant: str = Field(default="master", max_length=32, nullable=False)
    source_file_id: Optional[str] = Field(
        default=None,
        foreign_key="file.id",
        max_length=36,
        nullable=True,
    )
    image_width: Optional[int] = Field(default=None, nullable=True)
    image_height: Optional[int] = Field(default=None, nullable=True)

    # Soft-delete: row stays for audit; a GC sweep removes the blob + hard-deletes later.
    deleted_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
