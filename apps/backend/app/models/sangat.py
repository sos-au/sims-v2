"""Sangat and SangatAddress models."""

from datetime import datetime
from enum import Enum
from typing import TYPE_CHECKING, Optional

import sqlalchemy as sa
from sqlmodel import Field, Relationship, SQLModel

from app.core.time import UTCDateTime
from app.models.base import AuditBase
from app.models.centre import AustralianState

if TYPE_CHECKING:
    from app.models.sevadar import Sevadar


class GenderEnum(str, Enum):
    M = "M"
    F = "F"
    O = "O"  # noqa: E741
    U = "U"


class TitleEnum(str, Enum):
    MR = "Mr"
    MRS = "Mrs"
    MS = "Ms"
    DR = "Dr"
    OTHER = "Other"


class SangatStatus(str, Enum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    DECEASED = "DECEASED"
    MOVED = "MOVED"


class ContactPreference(str, Enum):
    YES = "YES"
    NO = "NO"
    UNSPECIFIED = "UNSPECIFIED"


class AddressType(str, Enum):
    HOME = "HOME"
    POSTAL = "POSTAL"
    OTHER = "OTHER"


# ---------------------------------------------------------------------------
# Sangat
# ---------------------------------------------------------------------------


class Sangat(AuditBase, table=True):
    __tablename__ = "sangat"

    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    first_name: Optional[str] = Field(default=None, max_length=100)
    last_name: Optional[str] = Field(default=None, max_length=255)
    middle_name: Optional[str] = Field(default=None, max_length=100)
    preferred_name: Optional[str] = Field(default=None, max_length=100)
    gender: Optional[GenderEnum] = Field(default=None, nullable=True)
    title: Optional[TitleEnum] = Field(
        default=None,
        sa_column=sa.Column(
            sa.Enum(
                TitleEnum,
                name="titleenum",
                values_callable=lambda enum: [item.value for item in enum],
            ),
            nullable=True,
        ),
    )
    # Person-level facts (single source of truth; sevadar reads/writes reroute here)
    birth_year: Optional[int] = Field(default=None, nullable=True)
    current_occupation: Optional[str] = Field(default=None, max_length=100)
    mobile: Optional[str] = Field(default=None, max_length=20)
    alt_phone: Optional[str] = Field(default=None, max_length=20)
    email: Optional[str] = Field(default=None, max_length=255)
    status: SangatStatus = Field(default=SangatStatus.ACTIVE, nullable=False)
    contact_preference: ContactPreference = Field(
        default=ContactPreference.UNSPECIFIED, nullable=False
    )
    comments: Optional[str] = Field(default=None, nullable=True)
    deleted_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)

    # Relationships
    addresses: list["SangatAddress"] = Relationship(back_populates="sangat")
    sevadar: Optional["Sevadar"] = Relationship(back_populates="sangat")


# ---------------------------------------------------------------------------
# SangatAddress
# ---------------------------------------------------------------------------


class SangatAddress(AuditBase, table=True):
    __tablename__ = "sangat_address"

    sangat_id: str = Field(foreign_key="sangat.id", max_length=36, nullable=False, index=True)
    address_type: AddressType = Field(default=AddressType.HOME, nullable=False)
    street_address: Optional[str] = Field(default=None, max_length=255)
    suburb: Optional[str] = Field(default=None, max_length=100)
    state: Optional[AustralianState] = Field(default=None, nullable=True)
    postcode: Optional[str] = Field(default=None, max_length=4)
    country: str = Field(default="Australia", max_length=100, nullable=False)
    is_primary: bool = Field(default=True, nullable=False)

    # Relationships
    sangat: Optional[Sangat] = Relationship(back_populates="addresses")


# ---------------------------------------------------------------------------
# API schemas
# ---------------------------------------------------------------------------


class SangatAddressRead(SQLModel):
    id: str
    address_type: AddressType
    street_address: Optional[str]
    suburb: Optional[str]
    state: Optional[AustralianState]
    postcode: Optional[str]
    country: str
    is_primary: bool


class SangatCreate(SQLModel):
    centre_id: str
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    middle_name: Optional[str] = None
    preferred_name: Optional[str] = None
    gender: Optional[GenderEnum] = None
    title: Optional[TitleEnum] = None
    mobile: Optional[str] = None
    alt_phone: Optional[str] = None
    email: Optional[str] = None
    status: SangatStatus = SangatStatus.ACTIVE
    contact_preference: ContactPreference = ContactPreference.UNSPECIFIED
    comments: Optional[str] = None


class SangatRead(SQLModel):
    id: str
    centre_id: str
    first_name: Optional[str]
    last_name: Optional[str]
    middle_name: Optional[str]
    preferred_name: Optional[str]
    gender: Optional[GenderEnum]
    title: Optional[TitleEnum]
    mobile: Optional[str]
    alt_phone: Optional[str]
    email: Optional[str]
    status: SangatStatus
    contact_preference: ContactPreference
    comments: Optional[str]
    addresses: list[SangatAddressRead] = []
