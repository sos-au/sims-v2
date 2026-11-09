"""Physical ID-card register (Decision 021 first schema slice / Plan 08 Package 2a)."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Annotated, Literal, Optional

from pydantic import StringConstraints, model_validator
from sqlalchemy import Column, ForeignKeyConstraint, String, Text, UniqueConstraint
from sqlmodel import Field, SQLModel

from app.core.time import UTCDateTime
from app.models.base import AuditBase


class IdCardStatus(str, Enum):
    DRAFT = "DRAFT"
    PRINTED = "PRINTED"
    ACTIVE = "ACTIVE"
    DAMAGED = "DAMAGED"
    REVOKED = "REVOKED"
    RETURNED = "RETURNED"
    DAMAGED_RETURNED = "DAMAGED_RETURNED"
    LOST = "LOST"
    REPLACED = "REPLACED"
    CANCELLED = "CANCELLED"


class IdCardHandoverTo(str, Enum):
    SELF = "SELF"
    OTHER = "OTHER"


class IdCardEventType(str, Enum):
    ISSUED = "ISSUED"
    MARKED_PRINTED = "MARKED_PRINTED"
    HANDED_OVER = "HANDED_OVER"
    REVOKED = "REVOKED"
    RETURNED = "RETURNED"
    DAMAGED = "DAMAGED"
    COMMENT = "COMMENT"
    REPRINTED = "REPRINTED"
    QR_RESET = "QR_RESET"
    QR_RESET_UNDONE = "QR_RESET_UNDONE"
    REINSTATED = "REINSTATED"
    NEW_CARD_ISSUED = "NEW_CARD_ISSUED"


class PrintFormat(str, Enum):
    PDF = "PDF"
    BADGY = "BADGY"
    UNKNOWN = "UNKNOWN"


class ReprintReason(str, Enum):
    DAMAGED = "DAMAGED"
    OTHER = "OTHER"


class IdCardEventSource(str, Enum):
    UI = "UI"
    API = "API"
    SYSTEM = "SYSTEM"
    MIGRATION = "MIGRATION"


LIVE_ID_CARD_STATUSES: frozenset[IdCardStatus] = frozenset(
    {
        IdCardStatus.DRAFT,
        IdCardStatus.PRINTED,
        IdCardStatus.ACTIVE,
        IdCardStatus.DAMAGED,
    }
)


class IdCard(AuditBase, table=True):
    __tablename__ = "id_card"

    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    sevadar_id: str = Field(foreign_key="sevadar.id", max_length=36, nullable=False, index=True)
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
    reason: Optional[str] = Field(default=None, max_length=2000, nullable=True)
    occurred_at: datetime = Field(sa_type=UTCDateTime, nullable=False, index=True)
    evidence_ref: Optional[str] = Field(default=None, max_length=255, nullable=True)
    print_format: Optional[str] = Field(default=None, sa_column=Column(String(16), nullable=True))
    same_qr_code: Optional[bool] = Field(default=None, nullable=True)
    reason_code: Optional[str] = Field(default=None, sa_column=Column(String(32), nullable=True))
    from_status: Optional[str] = Field(default=None, sa_column=Column(String(32), nullable=True))
    qr_credential_id: Optional[str] = Field(default=None, max_length=36, nullable=True)


# ---------------------------------------------------------------------------
# API schemas
# ---------------------------------------------------------------------------


class QrResetReason(str, Enum):
    CARD_DAMAGED_RETURNED = "CARD_DAMAGED_RETURNED"
    CARD_LOST = "CARD_LOST"
    OTHER = "OTHER"


class QrResetRequest(SQLModel):
    reason_code: QrResetReason
    reason: Optional[str] = Field(default=None, max_length=500)


class QrResetUndoRequest(SQLModel):
    confirm_cancel_printed: bool = False


class CardLifecycleRequest(SQLModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class CardCommentRequest(SQLModel):
    comment: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class CardBulkCommentRequest(CardCommentRequest):
    card_ids: list[Annotated[str, Field(min_length=1, max_length=36)]] = Field(
        min_length=1,
        max_length=500,
    )


class IdCardHandoverBody(SQLModel):
    handed_to: IdCardHandoverTo
    handover_details: Optional[str] = Field(default=None, max_length=255)


class IdCardTransition(SQLModel):
    to_status: IdCardStatus
    reason: Optional[str] = Field(default=None, max_length=500)
    handover: Optional[IdCardHandoverBody] = None
    comments: Optional[str] = Field(default=None, max_length=2000)
    print_format: Optional[PrintFormat] = None
    reprint_reason_code: Optional[ReprintReason] = None
    reprint_reason: Optional[str] = Field(default=None, max_length=500)


class IdCardBulkTransition(SQLModel):
    card_ids: list[Annotated[str, Field(min_length=1, max_length=36)]] = Field(
        min_length=1,
        max_length=500,
    )
    to_status: IdCardStatus
    # Required only for REVOKED. A reprint carries its own reason fields below;
    # a handover note is optional, as for a single card.
    reason: Optional[str] = Field(default=None, max_length=500)
    handover: Optional[IdCardHandoverBody] = None
    print_format: Optional[PrintFormat] = None
    reprint_reason_code: Optional[ReprintReason] = None
    reprint_reason: Optional[str] = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_bulk_status(self) -> "IdCardBulkTransition":
        if self.to_status not in {
            IdCardStatus.PRINTED,
            IdCardStatus.ACTIVE,
            IdCardStatus.REVOKED,
        }:
            raise ValueError("Bulk transition supports PRINTED, ACTIVE, or REVOKED.")
        if self.to_status == IdCardStatus.REVOKED and not (self.reason or "").strip():
            raise ValueError("reason must not be blank.")
        if self.to_status == IdCardStatus.ACTIVE:
            if self.handover is None:
                raise ValueError("handover is required when activating cards.")
            if (
                self.handover.handed_to == IdCardHandoverTo.OTHER
                and not (self.handover.handover_details or "").strip()
            ):
                raise ValueError("handover_details required when handed_to is OTHER.")
        elif self.handover is not None:
            raise ValueError("handover is only valid when activating cards.")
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
    card_id: Optional[str] = None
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
    photo_url: Optional[str] = None
    can_reinstate: bool = False
    can_issue_new: bool = False
    reinstate_blocked_reason: Optional[str] = None
    issue_new_blocked_reason: Optional[str] = None
    download_format: Optional[PrintFormat] = None
    printed_before: bool = False
    # The reprint reason SIMS records itself for the first print of a card made by a
    # QR reset or Issue new card; None when the operator must give one.
    auto_reprint_reason: Optional[str] = None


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


class PaperPrintRequest(SQLModel):
    centre_id: str = Field(min_length=1, max_length=36)
    sevadar_ids: list[str] = Field(min_length=1, max_length=500)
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


class IdCardBulkTransitionResponse(SQLModel):
    items: list[IdCardDetail]


class CardHistoryCounts(SQLModel):
    printed: int = 0
    reprinted: int = 0
    qr_reset: int = 0
    revoked: int = 0
    reinstated: int = 0
    new_card_issued: int = 0


class CardHistoryItem(SQLModel):
    occurred_at: datetime
    event_type: str
    actor_name: Optional[str] = None
    print_format: Optional[str] = None
    same_qr_code: Optional[bool] = None
    reason_code: Optional[str] = None
    reason: Optional[str] = None
    card_status: IdCardStatus


class CardFaceRead(SQLModel):
    """What the paper card prints, so the profile draws the same card."""

    sos_label: str
    centre_name: str
    return_address: list[str]


class CardHistoryRead(SQLModel):
    time_zone: str
    counts: CardHistoryCounts
    items: list[CardHistoryItem]
    reset_qr_blocked_reason: Optional[str] = None
    undo_qr_reset_blocked_reason: Optional[str] = None
    mark_printed_blocked_reason: Optional[str] = None
    # The newest accepted QR check-in or check-out with the current card's code.
    last_used_at: Optional[datetime] = None
    card_face: CardFaceRead
