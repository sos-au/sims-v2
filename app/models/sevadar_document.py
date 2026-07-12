"""Sevadar documents — an admin-managed document-type catalog plus the actual
per-sevadar uploaded files.

Mirrors the legacy SevadarDoc/Sevadar_Document split, but delegates real file
storage to the existing generic ``File`` model (app.models.file) instead of a
raw upload field — this row just carries the sevadar/type/date metadata and
points at the File row.
"""

from datetime import date
from typing import Optional

from sqlmodel import Field, SQLModel

from app.models.base import AuditBase


class SevadarDocumentType(AuditBase, table=True):
    __tablename__ = "sevadar_document_type"

    # Each centre manages its own catalog — same name can exist per centre.
    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    name: str = Field(max_length=100, nullable=False)
    # Drives the "missing required documents" indicator on a sevadar's profile.
    is_required: bool = Field(default=False, nullable=False)
    is_active: bool = Field(default=True, nullable=False)


class SevadarDocument(AuditBase, table=True):
    __tablename__ = "sevadar_document"

    sevadar_id: str = Field(
        foreign_key="sevadar.id", max_length=36, nullable=False, index=True
    )
    document_type_id: str = Field(
        foreign_key="sevadar_document_type.id", max_length=36, nullable=False, index=True
    )
    document_date: Optional[date] = Field(default=None, nullable=True)
    file_id: str = Field(foreign_key="file.id", max_length=36, nullable=False)


# ---------------------------------------------------------------------------
# API schemas
# ---------------------------------------------------------------------------


class SevadarDocumentTypeCreate(SQLModel):
    centre_id: str
    name: str
    is_required: bool = False


class SevadarDocumentTypeUpdate(SQLModel):
    name: Optional[str] = None
    is_required: Optional[bool] = None
    is_active: Optional[bool] = None


class SevadarDocumentTypeRead(SQLModel):
    id: str
    centre_id: str
    name: str
    is_required: bool
    is_active: bool


class SevadarDocumentRead(SQLModel):
    id: str
    sevadar_id: str
    document_type_id: str
    document_type_name: str
    document_date: Optional[date] = None
    file_id: str
    original_filename: Optional[str] = None
    size_bytes: int
    uploaded_at: str
