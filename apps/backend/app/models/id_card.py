"""Physical ID-card register (Decision 021 first schema slice / Plan 08 Package 2a)."""

from __future__ import annotations

import re
from datetime import datetime
from enum import Enum
from typing import Annotated, Literal, Optional

from pydantic import model_validator
from sqlalchemy import Column, ForeignKeyConstraint, String, Text, UniqueConstraint
from sqlmodel import Field, SQLModel

from app.core.time import UTCDateTime
from app.models.base import AuditBase


class IdCardStatus(str, Enum):
    DRAFT = "DRAFT"
    READY = "READY"
    PRINTED = "PRINTED"
    PRINT_FAILED = "PRINT_FAILED"
    DISTRIBUTION_PENDING = "DISTRIBUTION_PENDING"
    ACTIVE = "ACTIVE"
    DAMAGED = "DAMAGED"
    REVOKED = "REVOKED"
    REPLACED = "REPLACED"
    RETURNED = "RETURNED"
    VOID = "VOID"


class IdCardHandoverTo(str, Enum):
    SELF = "SELF"
    OTHER = "OTHER"


class IdCardEventType(str, Enum):
    ISSUED = "ISSUED"
    MARKED_READY = "MARKED_READY"
    MARKED_PRINTED = "MARKED_PRINTED"
    PRINT_FAILED = "PRINT_FAILED"
    DISTRIBUTION_STARTED = "DISTRIBUTION_STARTED"
    HANDED_OVER = "HANDED_OVER"
    EXPIRED = "EXPIRED"
    REVOKED = "REVOKED"
    VOIDED = "VOIDED"
    RETURNED = "RETURNED"
    DAMAGED = "DAMAGED"
    REPLACED = "REPLACED"
    COMMENT = "COMMENT"


class IdCardEventSource(str, Enum):
    UI = "UI"
    API = "API"
    SYSTEM = "SYSTEM"
    MIGRATION = "MIGRATION"


LIVE_ID_CARD_STATUSES: frozenset[IdCardStatus] = frozenset(
    {
        IdCardStatus.DRAFT,
        IdCardStatus.READY,
        IdCardStatus.PRINTED,
        IdCardStatus.DISTRIBUTION_PENDING,
        IdCardStatus.ACTIVE,
        IdCardStatus.DAMAGED,
    }
)


class IdCard(AuditBase, table=True):
    __tablename__ = "id_card"
    __table_args__ = (UniqueConstraint("centre_id", "card_code", name="uq_id_card_centre_code"),)

    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    sevadar_id: str = Field(foreign_key="sevadar.id", max_length=36, nullable=False, index=True)
    card_code: str = Field(max_length=64, nullable=False, index=True)
    status: IdCardStatus = Field(
        default=IdCardStatus.DRAFT,
        sa_column=Column(String(32), nullable=False, index=True),
    )
    issued_at: datetime = Field(sa_type=UTCDateTime, nullable=False, index=True)
    qr_credential_id: Optional[str] = Field(
        default=None, foreign_key="qr_credential.id", max_length=36, nullable=True, index=True
    )
    replaced_by_id: Optional[str] = Field(
        default=None,
        foreign_key="id_card.id",
        max_length=36,
        nullable=True,
        index=True,
    )
    replaces_id: Optional[str] = Field(
        default=None,
        foreign_key="id_card.id",
        max_length=36,
        nullable=True,
        index=True,
    )
    handed_over_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
    handed_to: Optional[IdCardHandoverTo] = Field(
        default=None, sa_column=Column(String(16), nullable=True)
    )
    handover_details: Optional[str] = Field(default=None, max_length=255, nullable=True)
    comments: Optional[str] = Field(default=None, max_length=2000, nullable=True)
    # Set to sevadar_id while status is live — enforces one live card per sevadar.
    active_key: Optional[str] = Field(default=None, max_length=36, nullable=True, unique=True)


class IdCardEvent(AuditBase, table=True):
    __tablename__ = "id_card_event"

    id_card_id: str = Field(foreign_key="id_card.id", max_length=36, nullable=False, index=True)
    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    batch_id: Optional[str] = Field(
        default=None,
        foreign_key="id_card_batch.id",
        max_length=36,
        nullable=True,
        index=True,
    )
    event_type: IdCardEventType = Field(sa_column=Column(String(32), nullable=False, index=True))
    actor_user_id: Optional[str] = Field(default=None, max_length=36, nullable=True, index=True)
    source: IdCardEventSource = Field(
        default=IdCardEventSource.API,
        sa_column=Column(String(16), nullable=False),
    )
    reason: Optional[str] = Field(default=None, max_length=500, nullable=True)
    occurred_at: datetime = Field(sa_type=UTCDateTime, nullable=False, index=True)
    evidence_ref: Optional[str] = Field(default=None, max_length=255, nullable=True)


# ---------------------------------------------------------------------------
# API schemas
# ---------------------------------------------------------------------------


class IdCardCreate(SQLModel):
    sevadar_id: str = Field(min_length=1, max_length=36)
    comments: Optional[str] = Field(default=None, max_length=2000)
    qr_credential_id: Optional[str] = Field(default=None, max_length=36)
    initial_status: IdCardStatus = IdCardStatus.DRAFT


class IdCardHandoverBody(SQLModel):
    handed_to: IdCardHandoverTo
    handover_details: Optional[str] = Field(default=None, max_length=255)


class IdCardTransition(SQLModel):
    to_status: IdCardStatus
    reason: Optional[str] = Field(default=None, max_length=500)
    handover: Optional[IdCardHandoverBody] = None
    comments: Optional[str] = Field(default=None, max_length=2000)


class IdCardBulkTransition(SQLModel):
    card_ids: list[Annotated[str, Field(min_length=1, max_length=36)]] = Field(
        min_length=1,
        max_length=500,
    )
    to_status: IdCardStatus
    reason: str = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def validate_bulk_status(self) -> "IdCardBulkTransition":
        if self.to_status != IdCardStatus.VOID:
            raise ValueError("Bulk transition currently supports VOID only.")
        if not self.reason.strip():
            raise ValueError("reason must not be blank.")
        return self


class IdCardEventRead(SQLModel):
    id: str
    id_card_id: str
    event_type: IdCardEventType
    actor_user_id: Optional[str] = None
    source: IdCardEventSource
    reason: Optional[str] = None
    occurred_at: datetime
    evidence_ref: Optional[str] = None


class IdCardRead(SQLModel):
    id: str
    centre_id: str
    sevadar_id: str
    sevadar_human_ref: Optional[str] = None
    card_code: str
    status: IdCardStatus
    issued_at: datetime
    qr_credential_id: Optional[str] = None
    replaced_by_id: Optional[str] = None
    replaces_id: Optional[str] = None
    handed_over_at: Optional[datetime] = None
    handed_to: Optional[IdCardHandoverTo] = None
    handover_details: Optional[str] = None
    comments: Optional[str] = None
    sevadar_first_name: Optional[str] = None
    sevadar_last_name: Optional[str] = None
    simsv1_sevadar_id: Optional[int] = None
    simsv1_card_id: Optional[str] = None
    photo_url: Optional[str] = None


class IdCardDetail(IdCardRead):
    events: list[IdCardEventRead] = []


class IdCardListResponse(SQLModel):
    total: int
    items: list[IdCardRead]


class IdCardBatchStatus(str, Enum):
    DRAFT = "DRAFT"
    OUTPUT_GENERATED = "OUTPUT_GENERATED"
    OUTPUT_FAILED = "OUTPUT_FAILED"


class IdCardOutputFormat(str, Enum):
    PAPER_PDF = "PAPER_PDF"
    BADGY_XLSX = "BADGY_XLSX"


class IdCardTemplate(AuditBase, table=True):
    """Approved centre-scoped data contract shared by card output adapters."""

    __tablename__ = "id_card_template"
    __table_args__ = (
        UniqueConstraint(
            "centre_id",
            "template_key",
            "version",
            name="uq_id_card_template_centre_key_version",
        ),
        UniqueConstraint("id", "centre_id", name="uq_id_card_template_id_centre"),
    )

    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    template_key: str = Field(max_length=64, nullable=False, index=True)
    version: str = Field(max_length=32, nullable=False)
    sos_label: str = Field(max_length=64, nullable=False)
    return_address_label: str = Field(max_length=128, nullable=False)
    badgy_barcode_template: str = Field(max_length=255, nullable=False)
    badgy_local_root: str = Field(max_length=255, nullable=False)
    card_id_column: str = Field(max_length=16, nullable=False)
    is_approved: bool = Field(default=False, nullable=False, index=True)
    is_active: bool = Field(default=True, nullable=False, index=True)
    owner_user_id: Optional[str] = Field(default=None, max_length=36, nullable=True)
    approved_by: Optional[str] = Field(default=None, max_length=36, nullable=True)
    approved_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)


class IdCardTemplateCreate(SQLModel):
    centre_id: str = Field(min_length=1, max_length=36)
    version: str = Field(min_length=2, max_length=32)
    sos_label: str = Field(min_length=1, max_length=64)
    return_address_label: str = Field(min_length=1, max_length=128)
    badgy_barcode_template: str = Field(min_length=1, max_length=255)
    badgy_local_root: str = Field(min_length=1, max_length=255)
    card_id_column: Literal["Text4", "Text5"] = "Text5"

    @model_validator(mode="after")
    def validate_barcode_template(self) -> "IdCardTemplateCreate":
        if not re.fullmatch(r"v[0-9]+", self.version):
            raise ValueError("version must use v followed by digits, such as v2.")
        if not self.sos_label.strip() or not self.return_address_label.strip():
            raise ValueError("sos_label and return_address_label must not be blank.")
        template = self.badgy_barcode_template
        without_token = template.replace("{token}", "")
        if template.count("{token}") != 1 or re.search(r"[{}]", without_token):
            raise ValueError("badgy_barcode_template must contain one {token} placeholder.")
        return self


class IdCardTemplateRead(SQLModel):
    id: str
    centre_id: str
    template_key: str
    version: str
    sos_label: str
    return_address_label: str
    badgy_barcode_template: str
    badgy_local_root: str
    card_id_column: str
    is_approved: bool
    is_active: bool
    owner_user_id: Optional[str] = None
    approved_by: Optional[str] = None
    approved_at: Optional[datetime] = None


class IdCardBatch(AuditBase, table=True):
    """Decision 021 batch row shared by Paper and Badgy output adapters."""

    __tablename__ = "id_card_batch"
    __table_args__ = (
        ForeignKeyConstraint(
            ["template_id", "centre_id"],
            ["id_card_template.id", "id_card_template.centre_id"],
            name="fk_id_card_batch_template_centre",
        ),
    )

    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    template_id: Optional[str] = Field(
        default=None,
        max_length=36,
        nullable=True,
        index=True,
    )
    template_version: Optional[str] = Field(default=None, max_length=32, nullable=True)
    template_hash: Optional[str] = Field(default=None, max_length=64, nullable=True)
    batch_number: str = Field(max_length=64, nullable=False, index=True)
    status: IdCardBatchStatus = Field(
        default=IdCardBatchStatus.DRAFT,
        sa_column=Column(String(32), nullable=False, index=True),
    )
    output_format: IdCardOutputFormat = Field(
        default=IdCardOutputFormat.PAPER_PDF,
        sa_column=Column(String(32), nullable=False, index=True),
    )
    item_count: int = Field(default=0, nullable=False)
    warning_count: int = Field(default=0, nullable=False)
    output_checksum: Optional[str] = Field(default=None, max_length=64, nullable=True)
    selection_snapshot_hash: Optional[str] = Field(default=None, max_length=64, nullable=True)
    selection_snapshot: Optional[str] = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )


class IdCardBatchItem(AuditBase, table=True):
    __tablename__ = "id_card_batch_item"
    __table_args__ = (UniqueConstraint("batch_id", "card_id", name="uq_id_card_batch_item_card"),)

    batch_id: str = Field(foreign_key="id_card_batch.id", max_length=36, nullable=False, index=True)
    card_id: str = Field(foreign_key="id_card.id", max_length=36, nullable=False, index=True)
    sevadar_id: str = Field(foreign_key="sevadar.id", max_length=36, nullable=False, index=True)
    print_order: int = Field(nullable=False)
    validation_state: str = Field(default="OK", max_length=32, nullable=False)
    photo_source: str = Field(default="PHOTO", max_length=32, nullable=False)
    exclusion_reason: Optional[str] = Field(default=None, max_length=255, nullable=True)
    qr_token_ciphertext: Optional[str] = Field(default=None, max_length=512, nullable=True)


class IdCardBatchRead(SQLModel):
    id: str
    centre_id: str
    batch_number: str
    status: IdCardBatchStatus
    output_format: IdCardOutputFormat
    item_count: int
    warning_count: int
    output_checksum: Optional[str] = None
    template_version: Optional[str] = None
    created_at: datetime
    selected_sevadar_ids: list[str] = Field(default_factory=list)
    placeholder_sevadar_ids: list[str] = Field(default_factory=list)
    placeholder_reason: Optional[str] = None


class PaperPrintCandidate(SQLModel):
    sevadar_id: str
    sevadar_human_ref: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    gender: Optional[str] = None
    simsv1_sevadar_id: Optional[int] = None
    simsv1_card_id: Optional[str] = None
    photo_url: Optional[str] = None
    has_photo: bool = False
    has_active_qr: bool = False


class PaperPrintCandidateList(SQLModel):
    total: int
    items: list[PaperPrintCandidate]


class PaperPrintRequest(SQLModel):
    centre_id: str = Field(min_length=1, max_length=36)
    sevadar_ids: list[str] = Field(min_length=1, max_length=500)
    selection_revision: Optional[str] = Field(default=None, min_length=1, max_length=64)
    batch_id: Optional[str] = Field(default=None, max_length=36)
    placeholder_sevadar_ids: list[str] = Field(default_factory=list, max_length=500)
    placeholder_reason: Optional[str] = Field(default=None, max_length=500)
    require_photo: Literal[True] = True

    @model_validator(mode="after")
    def photo_is_required(self) -> "PaperPrintRequest":
        if not self.require_photo:
            raise ValueError("Paper print requires a photo for every card.")
        if self.placeholder_sevadar_ids and not (self.placeholder_reason or "").strip():
            raise ValueError("placeholder_reason is required when using placeholder photos.")
        return self


class PaperPrintResultMeta(SQLModel):
    batch_id: str
    batch_number: str
    item_count: int
    warning_count: int
    skipped_missing_photo: int
    output_checksum: str
    card_ids: list[str]


class IdCardBulkTransitionResponse(SQLModel):
    items: list[IdCardDetail]
