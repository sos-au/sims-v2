"""Physical ID-card register (Decision 021 first schema slice / Plan 08 Package 2a)."""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Optional

from sqlalchemy import Column, String, UniqueConstraint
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
    EXPIRED = "EXPIRED"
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
        IdCardStatus.PRINT_FAILED,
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
    expires_at: Optional[date] = Field(default=None, nullable=True, index=True)
    qr_credential_id: Optional[str] = Field(
        default=None, foreign_key="qr_credential.id", max_length=36, nullable=True, index=True
    )
    replaced_by_id: Optional[str] = Field(default=None, max_length=36, nullable=True, index=True)
    replaces_id: Optional[str] = Field(default=None, max_length=36, nullable=True, index=True)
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
    batch_id: Optional[str] = Field(default=None, max_length=36, nullable=True, index=True)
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
    sevadar_id: str
    expires_at: Optional[date] = None
    comments: Optional[str] = None
    qr_credential_id: Optional[str] = None
    initial_status: IdCardStatus = IdCardStatus.DRAFT


class IdCardHandoverBody(SQLModel):
    handed_to: IdCardHandoverTo
    handover_details: Optional[str] = None


class IdCardTransition(SQLModel):
    to_status: IdCardStatus
    reason: Optional[str] = None
    handover: Optional[IdCardHandoverBody] = None
    expires_at: Optional[date] = None
    comments: Optional[str] = None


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
    card_code: str
    status: IdCardStatus
    issued_at: datetime
    expires_at: Optional[date] = None
    qr_credential_id: Optional[str] = None
    replaced_by_id: Optional[str] = None
    replaces_id: Optional[str] = None
    handed_over_at: Optional[datetime] = None
    handed_to: Optional[IdCardHandoverTo] = None
    handover_details: Optional[str] = None
    comments: Optional[str] = None
    sevadar_first_name: Optional[str] = None
    sevadar_last_name: Optional[str] = None
    legacy_sevadar_id: Optional[int] = None
    photo_url: Optional[str] = None
    is_expired: bool = False


class IdCardDetail(IdCardRead):
    events: list[IdCardEventRead] = []


class IdCardListResponse(SQLModel):
    total: int
    items: list[IdCardRead]
