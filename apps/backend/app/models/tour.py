"""Master Tour cycle foundation models."""

import base64
from datetime import UTC, datetime
from enum import Enum
from typing import Optional

from pydantic import ConfigDict, field_validator, model_validator
from sqlalchemy import CheckConstraint, ForeignKeyConstraint, Index, UniqueConstraint
from sqlmodel import Field, SQLModel

from app.core.time import UTCDateTime
from app.models.base import AuditBase


class TourCycleStatus(str, Enum):
    DRAFT = "DRAFT"
    OPEN = "OPEN"
    FREEZE_REQUESTED = "FREEZE_REQUESTED"
    FROZEN = "FROZEN"
    PUBLISHED = "PUBLISHED"
    CANCELLED = "CANCELLED"
    ABANDONED = "ABANDONED"


class TourCycleAction(str, Enum):
    OPEN = "OPEN"


class TourSignatureAlgorithm(str, Enum):
    ED25519 = "Ed25519"


class TourCanonicalisationVersion(str, Enum):
    RFC8785_V1 = "RFC8785-1"


class TourEoiBundleStatus(str, Enum):
    STAGED = "STAGED"
    QUARANTINED = "QUARANTINED"
    SEQUENCE_GAP = "SEQUENCE_GAP"
    CONFLICT = "CONFLICT"


class TourCycle(AuditBase, table=True):
    __tablename__ = "tour_cycle"
    __table_args__ = (
        UniqueConstraint("centre_id", "cycle_year", name="uq_tour_cycle_centre_year"),
    )

    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    name: str = Field(max_length=200, nullable=False)
    cycle_year: int = Field(nullable=False, index=True)
    eoi_open_at: datetime = Field(sa_type=UTCDateTime, nullable=False)
    eoi_close_at: datetime = Field(sa_type=UTCDateTime, nullable=False)
    attendance_cutoff_at: datetime = Field(sa_type=UTCDateTime, nullable=False)
    status: TourCycleStatus = Field(
        default=TourCycleStatus.DRAFT, max_length=24, nullable=False, index=True
    )
    notes: Optional[str] = Field(default=None, max_length=500, nullable=True)


class TourEoiSource(AuditBase, table=True):
    __tablename__ = "tour_eoi_source"
    __table_args__ = (
        UniqueConstraint(
            "cycle_id",
            "issuer_namespace",
            "form_namespace",
            name="uq_tour_eoi_source_identity",
        ),
        UniqueConstraint("id", "cycle_id", name="uq_tour_eoi_source_id_cycle"),
        Index("ix_tour_eoi_source_cycle", "cycle_id"),
        CheckConstraint(
            "last_staged_sequence >= 0 AND last_staged_sequence <= 2147483647",
            name="ck_tour_eoi_source_sequence",
        ),
    )

    cycle_id: str = Field(foreign_key="tour_cycle.id", max_length=36, nullable=False)
    issuer_namespace: str = Field(max_length=100, nullable=False)
    form_namespace: str = Field(max_length=100, nullable=False)
    key_id: str = Field(max_length=100, nullable=False)
    algorithm: TourSignatureAlgorithm = Field(
        default=TourSignatureAlgorithm.ED25519, max_length=20, nullable=False
    )
    canonicalisation_version: TourCanonicalisationVersion = Field(
        default=TourCanonicalisationVersion.RFC8785_V1, max_length=20, nullable=False
    )
    public_key: str = Field(max_length=128, nullable=False)
    is_active: bool = Field(default=True, nullable=False)
    last_staged_sequence: int = Field(default=0, nullable=False)
    last_staged_hash: Optional[str] = Field(default=None, max_length=64, nullable=True)


class TourEoiBundle(AuditBase, table=True):
    __tablename__ = "tour_eoi_bundle"
    __table_args__ = (
        Index("ix_tour_eoi_bundle_source_sequence", "source_id", "source_sequence"),
        Index("ix_tour_eoi_bundle_status", "status"),
        UniqueConstraint(
            "source_id",
            "bundle_id",
            "envelope_sha256",
            name="uq_tour_eoi_bundle_identity",
        ),
        ForeignKeyConstraint(
            ["source_id", "cycle_id"],
            ["tour_eoi_source.id", "tour_eoi_source.cycle_id"],
            name="fk_tour_eoi_bundle_source_cycle",
        ),
        CheckConstraint(
            "source_sequence >= 1 AND source_sequence <= 2147483647",
            name="ck_tour_eoi_bundle_sequence",
        ),
        CheckConstraint(
            "previous_sequence IS NULL OR (previous_sequence >= 1 "
            "AND previous_sequence <= 2147483647)",
            name="ck_tour_eoi_bundle_previous_sequence",
        ),
        CheckConstraint(
            "row_count >= 0 AND row_count <= 10000", name="ck_tour_eoi_bundle_row_count"
        ),
        CheckConstraint(
            "byte_count >= 0 AND byte_count <= 2147483647",
            name="ck_tour_eoi_bundle_byte_count",
        ),
        CheckConstraint(
            "status IN ('STAGED', 'QUARANTINED', 'SEQUENCE_GAP', 'CONFLICT')",
            name="ck_tour_eoi_bundle_status",
        ),
    )

    cycle_id: str = Field(max_length=36, nullable=False)
    source_id: str = Field(max_length=36, nullable=False)
    bundle_id: str = Field(max_length=128, nullable=False)
    source_sequence: int = Field(nullable=False)
    previous_sequence: Optional[int] = Field(default=None, nullable=True)
    key_id: str = Field(max_length=100, nullable=False)
    algorithm: TourSignatureAlgorithm = Field(max_length=20, nullable=False)
    canonicalisation_version: TourCanonicalisationVersion = Field(
        default=TourCanonicalisationVersion.RFC8785_V1, max_length=20, nullable=False
    )
    public_key: str = Field(max_length=128, nullable=False)
    payload_sha256: str = Field(max_length=64, nullable=False)
    envelope_sha256: str = Field(max_length=64, nullable=False)
    signature: str = Field(max_length=128, nullable=False)
    row_count: int = Field(nullable=False)
    byte_count: int = Field(nullable=False)
    status: TourEoiBundleStatus = Field(max_length=20, nullable=False)
    rejection_reason: Optional[str] = Field(default=None, max_length=500, nullable=True)


def _public_key_bytes(value: str) -> bytes:
    try:
        decoded = base64.b64decode(value, validate=True)
    except ValueError as exc:
        raise ValueError("public_key must be base64") from exc
    if len(decoded) != 32:
        raise ValueError("public_key must contain one Ed25519 public key")
    return decoded


class TourEoiSourceCreate(SQLModel):
    model_config = ConfigDict(extra="forbid")

    issuer_namespace: str = Field(min_length=1, max_length=100)
    form_namespace: str = Field(min_length=1, max_length=100)
    key_id: str = Field(min_length=1, max_length=100)
    algorithm: TourSignatureAlgorithm = TourSignatureAlgorithm.ED25519
    canonicalisation_version: TourCanonicalisationVersion = TourCanonicalisationVersion.RFC8785_V1
    public_key: str = Field(
        min_length=44,
        max_length=44,
        schema_extra={"pattern": r"^[A-Za-z0-9+/]{43}=$"},
    )

    @field_validator("public_key")
    @classmethod
    def validate_public_key(cls, value: str) -> str:
        _public_key_bytes(value)
        return value


class TourEoiSourceRead(SQLModel):
    id: str
    cycle_id: str
    issuer_namespace: str
    form_namespace: str
    key_id: str
    algorithm: TourSignatureAlgorithm
    canonicalisation_version: TourCanonicalisationVersion
    is_active: bool
    last_staged_sequence: int


class TourEoiResponse(SQLModel):
    model_config = ConfigDict(extra="forbid")

    response_key: str = Field(min_length=1, max_length=255)
    revision: int = Field(ge=1)
    name: Optional[str] = Field(default=None, max_length=200)
    email: Optional[str] = Field(default=None, max_length=320)
    mobile: Optional[str] = Field(default=None, max_length=64)
    card_value: Optional[str] = Field(default=None, max_length=128)
    submitted_at: Optional[datetime] = None

    @field_validator("submitted_at")
    @classmethod
    def require_timezone(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("submitted_at must include a timezone")
        return value

    @model_validator(mode="after")
    def reject_surrogates(self) -> "TourEoiResponse":
        for value in self.model_dump(mode="python").values():
            if isinstance(value, str) and any(0xD800 <= ord(char) <= 0xDFFF for char in value):
                raise ValueError("response strings must not contain lone surrogate characters")
        return self


class TourEoiBundleCreate(SQLModel):
    model_config = ConfigDict(extra="forbid")

    cycle_id: str = Field(max_length=36)
    source_id: str = Field(max_length=36)
    bundle_id: str = Field(min_length=1, max_length=128)
    issuer_namespace: str = Field(min_length=1, max_length=100)
    form_namespace: str = Field(min_length=1, max_length=100)
    key_id: str = Field(min_length=1, max_length=100)
    algorithm: TourSignatureAlgorithm
    canonicalisation_version: TourCanonicalisationVersion
    source_sequence: int = Field(ge=1, le=2_147_483_647)
    previous_sequence: Optional[int] = Field(default=None, ge=1, le=2_147_483_647)
    payload_sha256: str = Field(
        min_length=64, max_length=64, schema_extra={"pattern": "^[0-9a-f]{64}$"}
    )
    signature: str = Field(min_length=1, max_length=128)
    responses: list[TourEoiResponse] = Field(max_length=10_000)

    @field_validator("payload_sha256")
    @classmethod
    def validate_payload_hash(cls, value: str) -> str:
        if any(character not in "0123456789abcdef" for character in value):
            raise ValueError("payload_sha256 must be a lowercase SHA-256 hex digest")
        return value

    @model_validator(mode="after")
    def validate_sequence(self) -> "TourEoiBundleCreate":
        if self.previous_sequence is not None and self.previous_sequence >= self.source_sequence:
            raise ValueError("previous_sequence must be less than source_sequence")
        for value in self.model_dump(mode="python").values():
            if isinstance(value, str) and any(0xD800 <= ord(char) <= 0xDFFF for char in value):
                raise ValueError("bundle strings must not contain lone surrogate characters")
        return self


class TourEoiBundleRead(SQLModel):
    id: str
    source_id: str
    bundle_id: str
    source_sequence: int
    key_id: str
    algorithm: TourSignatureAlgorithm
    canonicalisation_version: TourCanonicalisationVersion
    row_count: int
    byte_count: int
    payload_sha256: str
    envelope_sha256: str
    status: TourEoiBundleStatus
    rejection_reason: Optional[str] = None


class TourError(SQLModel):
    detail: str | dict[str, str]


def _utc_naive(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


class TourCycleCreate(SQLModel):
    centre_id: str
    name: str = Field(min_length=1, max_length=200)
    cycle_year: int = Field(ge=2000, le=2100)
    eoi_open_at: datetime
    eoi_close_at: datetime
    attendance_cutoff_at: datetime
    notes: Optional[str] = Field(default=None, max_length=500)

    @field_validator("eoi_open_at", "eoi_close_at", "attendance_cutoff_at")
    @classmethod
    def normalise_instants(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("cycle instants must include a timezone")
        return _utc_naive(value)

    @model_validator(mode="after")
    def validate_window(self) -> "TourCycleCreate":
        if self.eoi_close_at <= self.eoi_open_at:
            raise ValueError("eoi_close_at must be after eoi_open_at")
        if self.attendance_cutoff_at < self.eoi_close_at:
            raise ValueError("attendance_cutoff_at must not precede eoi_close_at")
        return self


class TourCycleTransitionRequest(SQLModel):
    action: TourCycleAction
    reason: Optional[str] = Field(default=None, max_length=500)


class TourCycleRead(SQLModel):
    id: str
    centre_id: str
    name: str
    cycle_year: int
    eoi_open_at: datetime
    eoi_close_at: datetime
    attendance_cutoff_at: datetime
    status: TourCycleStatus
    notes: Optional[str] = None
