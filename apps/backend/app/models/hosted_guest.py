"""Hosted guest profiles — local sevadar representation for cross-deployment visits."""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Optional

from pydantic import ConfigDict, field_validator
from sqlalchemy import Index, UniqueConstraint
from sqlmodel import Field, SQLModel

from app.core.time import UTCDateTime
from app.models.base import AuditBase


class HostedGuestStatus(str, Enum):
    ACTIVE = "ACTIVE"
    ENDED = "ENDED"


class HostedGuestProfile(AuditBase, table=True):
    """Links a local sevadar at the ops centre to a home-deployment identity."""

    __tablename__ = "hosted_guest_profile"
    __table_args__ = (
        UniqueConstraint("handoff_id", name="uq_hosted_guest_handoff_id"),
        Index("ix_hosted_guest_home", "home_sevadar_id", "home_centre_code"),
    )

    local_sevadar_id: str = Field(
        foreign_key="sevadar.id", max_length=36, nullable=False, index=True
    )
    ops_centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    home_sevadar_id: str = Field(max_length=36, nullable=False, index=True)
    home_centre_id: str = Field(max_length=36, nullable=False)
    home_centre_code: str = Field(max_length=10, nullable=False, index=True)
    home_centre_name: str = Field(max_length=255, nullable=False)
    handoff_id: str = Field(max_length=36, nullable=False)
    home_placement_id: Optional[str] = Field(default=None, max_length=36, nullable=True)
    status: str = Field(default=HostedGuestStatus.ACTIVE.value, max_length=16, nullable=False)
    valid_from: datetime = Field(sa_type=UTCDateTime, nullable=False)
    valid_to: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
    reason: Optional[str] = Field(default=None, max_length=255, nullable=True)
    payload_hash: str = Field(max_length=64, nullable=False)


class GuestHandoffCertificate(SQLModel):
    """Certificate summary for ops-centre matching by stable type code."""

    code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=100)
    expiry_date: Optional[date] = None


class GuestHandoffPacket(SQLModel):
    """Portable guest visit record exchanged between centre deployments.

    Photo bytes travel as base64 inside the packet so separate SIMS instances
    (no shared storage/URL) can recreate a local profile photo on import.
    """

    # Unknown packet keys remain available for version-1 hash verification.
    # Imports use declared fields.
    model_config = ConfigDict(extra="allow")

    version: int = Field(default=1, ge=1, le=1)
    handoff_id: str = Field(min_length=1, max_length=36)
    home_sevadar_id: str = Field(min_length=1, max_length=36)
    home_centre_id: str = Field(min_length=1, max_length=36)
    home_centre_code: str = Field(min_length=1, max_length=10)
    home_centre_name: str = Field(min_length=1, max_length=255)
    ops_centre_code: str = Field(min_length=1, max_length=10)
    first_name: Optional[str] = Field(default=None, max_length=100)
    last_name: Optional[str] = Field(default=None, max_length=255)
    preferred_name: Optional[str] = Field(default=None, max_length=100)
    title: Optional[str] = Field(default=None, max_length=20)
    gender: Optional[str] = Field(default=None, max_length=6)
    mobile: Optional[str] = Field(default=None, max_length=20)
    email: Optional[str] = Field(default=None, max_length=255)
    birth_year: Optional[int] = Field(default=None, ge=1900, le=2100)
    is_initiated: bool = False
    certificates: list[GuestHandoffCertificate] = Field(default_factory=list)
    # Optional embedded profile photo (portable; not a URL).
    photo_content_type: Optional[str] = Field(default=None, max_length=100)
    photo_filename: Optional[str] = Field(default=None, max_length=255)
    photo_sha256: Optional[str] = Field(default=None, min_length=64, max_length=64)
    photo_base64: Optional[str] = Field(default=None)
    home_placement_id: Optional[str] = Field(default=None, max_length=36)
    valid_from: datetime
    valid_to: Optional[datetime] = None
    reason: Optional[str] = Field(default=None, max_length=255)
    payload_hash: str = Field(min_length=64, max_length=64)

    @field_validator("home_centre_code", "ops_centre_code")
    @classmethod
    def upper_codes(cls, value: str) -> str:
        return value.strip().upper()

    @field_validator("gender")
    @classmethod
    def normalise_gender(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        gender = value.strip().upper()
        if gender in {"O", "U"}:
            return None
        if gender == "M":
            return "MALE"
        if gender == "F":
            return "FEMALE"
        if gender not in {"MALE", "FEMALE"}:
            raise ValueError("gender must be MALE or FEMALE")
        return gender


class GuestHandoffExportResponse(SQLModel):
    packet: GuestHandoffPacket
    filename: str


class HostedGuestImportRequest(SQLModel):
    packet: GuestHandoffPacket
    ops_centre_id: Optional[str] = Field(default=None, max_length=36)


class HostedGuestRecord(SQLModel):
    id: str
    local_sevadar_id: str
    ops_centre_id: str
    ops_centre_name: Optional[str] = None
    home_sevadar_id: str
    home_centre_code: str
    home_centre_name: str
    status: HostedGuestStatus
    valid_from: datetime
    valid_to: Optional[datetime] = None
    reason: Optional[str] = None
    handoff_id: str
    display_name: Optional[str] = None


class HostedGuestListResponse(SQLModel):
    items: list[HostedGuestRecord]
