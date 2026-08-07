"""Opaque, revocable QR credential history and API contracts."""

from datetime import datetime
from enum import Enum
from typing import Optional

from sqlalchemy import Column, String, UniqueConstraint
from sqlmodel import Field, SQLModel

from app.core.time import UTCDateTime
from app.models.base import AuditBase


class QrCredentialKind(str, Enum):
    OPAQUE = "OPAQUE"
    LEGACY = "LEGACY"


class QrCredentialStatus(str, Enum):
    ACTIVE = "ACTIVE"
    REPLACED = "REPLACED"
    REVOKED = "REVOKED"
    EXPIRED = "EXPIRED"


class QrCredentialRevocationReason(str, Enum):
    CARD_RETIRED = "card_retired"
    COMPROMISED = "compromised"
    MANUAL_REVOKE = "manual_revoke"
    MIGRATION = "migration"
    REPLACED = "replaced"
    RESTORED_PREVIOUS = "restored_previous"
    MIGRATED_PREVIOUS = "migrated_previous"
    EXPIRED = "expired"
    FIXTURE_RESET = "fixture_reset"


class QrCredentialRevokeReason(str, Enum):
    CARD_RETIRED = "card_retired"
    COMPROMISED = "compromised"
    MANUAL_REVOKE = "manual_revoke"
    MIGRATION = "migration"


class QrCredential(AuditBase, table=True):
    """Digest-only QR credential with append-only lifecycle history."""

    __tablename__ = "qr_credential"
    __table_args__ = (
        UniqueConstraint(
            "centre_id",
            "token_digest",
            name="uq_qr_credential_centre_digest",
        ),
    )

    sevadar_id: str = Field(foreign_key="sevadar.id", max_length=36, nullable=False, index=True)
    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    token_digest: str = Field(max_length=64, nullable=False, index=True)
    kind: QrCredentialKind = Field(max_length=16, nullable=False, index=True)
    status: QrCredentialStatus = Field(max_length=16, nullable=False, index=True)
    issued_at: datetime = Field(sa_type=UTCDateTime, nullable=False, index=True)
    expires_at: Optional[datetime] = Field(
        default=None, sa_type=UTCDateTime, nullable=True, index=True
    )
    revoked_at: Optional[datetime] = Field(
        default=None, sa_type=UTCDateTime, nullable=True, index=True
    )
    replacement_for_id: Optional[str] = Field(
        default=None, max_length=36, nullable=True, index=True
    )
    revocation_reason: Optional[QrCredentialRevocationReason] = Field(
        default=None, sa_column=Column(String(200), nullable=True)
    )
    active_key: Optional[str] = Field(default=None, max_length=36, nullable=True, unique=True)


class QrCredentialResolveRequest(SQLModel):
    token: str = Field(min_length=1, max_length=512)
    centre_id: str = Field(min_length=1, max_length=36)


class QrCredentialPreviewRequest(SQLModel):
    token: str = Field(min_length=1, max_length=512)


class QrCredentialResolveResponse(SQLModel):
    credential_id: str
    sevadar_id: str
    centre_id: str
    kind: QrCredentialKind
    expires_at: Optional[datetime] = None


class QrCredentialCheckInRequest(SQLModel):
    token: str = Field(min_length=1, max_length=512)
    centre_id: str = Field(min_length=1, max_length=36)
    seva_area_id: Optional[str] = Field(default=None, max_length=36)


class QrCredentialRevokeRequest(SQLModel):
    reason: QrCredentialRevokeReason


class QrCredentialRevokeResponse(SQLModel):
    revoked_count: int


class QrCredentialErrorResponse(SQLModel):
    detail: str
