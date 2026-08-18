"""Sevadar documents — an admin-managed document-type catalog plus the actual
per-sevadar uploaded files.

Mirrors the legacy SevadarDoc/Sevadar_Document split, but delegates real file
storage to the existing generic ``File`` model (app.models.file) instead of a
raw upload field — this row just carries the sevadar/type/date metadata and
points at the File row (nullable only for waived slots without a scan).
"""

from datetime import date, datetime
from typing import Optional

from sqlmodel import Field, SQLModel, UniqueConstraint

from app.models.base import AuditBase


class SevadarDocumentType(AuditBase, table=True):
    __tablename__ = "sevadar_document_type"
    __table_args__ = (
        UniqueConstraint("centre_id", "code", name="uq_sevadar_document_type_centre_code"),
    )

    # Each centre manages its own catalog — same name can exist per centre.
    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    name: str = Field(max_length=100, nullable=False)
    # Optional stable machine code (e.g. POLICE_CHECK). Plan 09b Product decision.
    code: Optional[str] = Field(default=None, max_length=32, nullable=True, index=True)
    # Drives the "missing required documents" indicator on a sevadar's profile.
    is_required: bool = Field(default=False, nullable=False)
    # When false, a new upload supersedes the previous active slot for this type.
    allows_multiple: bool = Field(default=False, nullable=False)
    requires_expiry: bool = Field(default=False, nullable=False)
    is_active: bool = Field(default=True, nullable=False)


class SevadarDocument(AuditBase, table=True):
    __tablename__ = "sevadar_document"

    sevadar_id: str = Field(foreign_key="sevadar.id", max_length=36, nullable=False, index=True)
    document_type_id: str = Field(
        foreign_key="sevadar_document_type.id", max_length=36, nullable=False, index=True
    )
    document_date: Optional[date] = Field(default=None, nullable=True)
    expiry_date: Optional[date] = Field(default=None, nullable=True)
    # Null when the slot is waived without an uploaded scan (Plan 09b).
    file_id: Optional[str] = Field(
        default=None, foreign_key="file.id", max_length=36, nullable=True
    )
    waived_at: Optional[datetime] = Field(default=None, nullable=True)
    waiver_note: Optional[str] = Field(default=None, max_length=255, nullable=True)
    superseded_at: Optional[datetime] = Field(default=None, nullable=True)
    superseded_by_id: Optional[str] = Field(
        default=None,
        foreign_key="sevadar_document.id",
        max_length=36,
        nullable=True,
        index=True,
    )


# ---------------------------------------------------------------------------
# API schemas
# ---------------------------------------------------------------------------


class SevadarDocumentTypeCreate(SQLModel):
    centre_id: str
    name: str
    code: Optional[str] = None
    is_required: bool = False
    allows_multiple: bool = False
    requires_expiry: bool = False


class SevadarDocumentTypeUpdate(SQLModel):
    name: Optional[str] = None
    code: Optional[str] = None
    is_required: Optional[bool] = None
    allows_multiple: Optional[bool] = None
    requires_expiry: Optional[bool] = None
    is_active: Optional[bool] = None


class SevadarDocumentTypeRead(SQLModel):
    id: str
    centre_id: str
    name: str
    code: Optional[str] = None
    is_required: bool
    allows_multiple: bool
    requires_expiry: bool
    is_active: bool


class SevadarDocumentRead(SQLModel):
    id: str
    sevadar_id: str
    document_type_id: str
    document_type_name: str
    document_date: Optional[date] = None
    expiry_date: Optional[date] = None
    file_id: Optional[str] = None
    original_filename: Optional[str] = None
    size_bytes: Optional[int] = None
    uploaded_at: str
    waived_at: Optional[str] = None
    waiver_note: Optional[str] = None


class DocumentWaiverCreate(SQLModel):
    document_type_id: str
    waiver_note: str


class DocumentChecklistItem(SQLModel):
    document_type_id: str
    document_type_name: str
    document_type_code: Optional[str] = None
    is_required: bool
    requires_expiry: bool
    status: str  # missing | present | expired | waived
    document_id: Optional[str] = None
    expiry_date: Optional[date] = None
    next_action: str
