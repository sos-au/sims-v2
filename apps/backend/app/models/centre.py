"""Centre model — represents a physical RSSB centre/satsang location."""

from enum import Enum
from typing import Optional

from pydantic import field_validator
from sqlalchemy import CheckConstraint
from sqlmodel import Field, SQLModel

from app.models.base import AuditBase


class AustralianState(str, Enum):
    NSW = "NSW"
    VIC = "VIC"
    WA = "WA"
    SA = "SA"
    QLD = "QLD"
    ACT = "ACT"
    TAS = "TAS"
    NT = "NT"


class Centre(AuditBase, table=True):
    __tablename__ = "centre"
    __table_args__ = (CheckConstraint("code = UPPER(code)", name="ck_centre_code_upper"),)

    name: str = Field(max_length=100, nullable=False)
    code: str = Field(max_length=10, unique=True, nullable=False, index=True)
    state: Optional[AustralianState] = Field(default=None, nullable=True)
    street_address: Optional[str] = Field(default=None, max_length=255)
    suburb: Optional[str] = Field(default=None, max_length=100)
    postcode: Optional[str] = Field(default=None, max_length=4)
    is_active: bool = Field(default=True, nullable=False)
    notes: Optional[str] = Field(default=None, nullable=True)

    @field_validator("code")
    @classmethod
    def normalise_code(cls, value: str) -> str:
        normalised = value.strip().upper()
        if not normalised:
            raise ValueError("Centre code must not be empty")
        return normalised


# ---------------------------------------------------------------------------
# API schemas
# ---------------------------------------------------------------------------


class CentreCreate(SQLModel):
    name: str
    code: str
    state: Optional[AustralianState] = None
    street_address: Optional[str] = None
    suburb: Optional[str] = None
    postcode: Optional[str] = None
    notes: Optional[str] = None


class CentreRead(SQLModel):
    id: str
    name: str
    code: str
    state: Optional[AustralianState]
    street_address: Optional[str]
    suburb: Optional[str]
    postcode: Optional[str]
    is_active: bool
    notes: Optional[str]
