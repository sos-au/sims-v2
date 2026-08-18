"""Centre model — represents a physical RSSB centre/satsang location."""

import re
from enum import Enum
from typing import Any, Optional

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


class CentreType(str, Enum):
    PARENT = "PARENT"
    SATELLITE = "SATELLITE"


_STATE_TIMEZONES = {
    "VIC": "Australia/Melbourne",
    "NSW": "Australia/Sydney",
    "ACT": "Australia/Sydney",
    "QLD": "Australia/Brisbane",
    "SA": "Australia/Adelaide",
    "WA": "Australia/Perth",
    "TAS": "Australia/Hobart",
    "NT": "Australia/Darwin",
}


def _normalise_centre_code(value: str) -> str:
    normalised = value.strip().upper()
    if not normalised:
        raise ValueError("Centre code must not be empty")
    if not re.fullmatch(r"[A-Z0-9_-]{1,10}", normalised):
        raise ValueError("Centre code must contain only letters, numbers, hyphens or underscores")
    return normalised


class Centre(AuditBase, table=True):
    __tablename__ = "centre"
    __table_args__ = (CheckConstraint("code = UPPER(code)", name="ck_centre_code_upper"),)

    name: str = Field(max_length=100, nullable=False)
    code: str = Field(max_length=10, unique=True, nullable=False, index=True)
    state: Optional[AustralianState] = Field(default=None, nullable=True)
    centre_type: CentreType = Field(default=CentreType.PARENT, nullable=False)
    parent_centre_id: Optional[str] = Field(
        default=None, foreign_key="centre.id", max_length=36, nullable=True, index=True
    )
    timezone: str = Field(default="Australia/Melbourne", max_length=64, nullable=False)
    street_address: Optional[str] = Field(default=None, max_length=255)
    suburb: Optional[str] = Field(default=None, max_length=100)
    postcode: Optional[str] = Field(default=None, max_length=4)
    is_active: bool = Field(default=True, nullable=False)
    topology_version: int = Field(default=1, nullable=False)
    notes: Optional[str] = Field(default=None, nullable=True)

    def __init__(self, **data: Any) -> None:
        if "timezone" not in data and data.get("state") is not None:
            state = getattr(data["state"], "value", data["state"])
            data["timezone"] = _STATE_TIMEZONES.get(state, "Australia/Melbourne")
        super().__init__(**data)

    @field_validator("code")
    @classmethod
    def normalise_code(cls, value: str) -> str:
        return _normalise_centre_code(value)


# ---------------------------------------------------------------------------
# API schemas
# ---------------------------------------------------------------------------


class CentreCreate(SQLModel):
    name: str
    code: str
    state: Optional[AustralianState] = None
    centre_type: CentreType = CentreType.PARENT
    parent_centre_id: Optional[str] = None
    timezone: str = "Australia/Melbourne"
    street_address: Optional[str] = None
    suburb: Optional[str] = None
    postcode: Optional[str] = None
    notes: Optional[str] = None

    @field_validator("code")
    @classmethod
    def normalise_code(cls, value: str) -> str:
        return _normalise_centre_code(value)

    def __init__(self, **data: Any) -> None:
        if "timezone" not in data and data.get("state") is not None:
            state = getattr(data["state"], "value", data["state"])
            data["timezone"] = _STATE_TIMEZONES.get(state, "Australia/Melbourne")
        super().__init__(**data)


class CentreUpdate(SQLModel):
    name: Optional[str] = None
    code: Optional[str] = None
    state: Optional[AustralianState] = None
    centre_type: Optional[CentreType] = None
    parent_centre_id: Optional[str] = None
    timezone: Optional[str] = None
    street_address: Optional[str] = None
    suburb: Optional[str] = None
    postcode: Optional[str] = None
    notes: Optional[str] = None
    is_active: Optional[bool] = None

    @field_validator("code")
    @classmethod
    def normalise_code(cls, value: str | None) -> str | None:
        return _normalise_centre_code(value) if value is not None else None


class CentreDeactivateRequest(SQLModel):
    reason: str = Field(default="Centre deactivated", min_length=1, max_length=255)


class CentreRead(SQLModel):
    id: str
    name: str
    code: str
    state: Optional[AustralianState]
    centre_type: CentreType
    parent_centre_id: Optional[str]
    timezone: str
    street_address: Optional[str]
    suburb: Optional[str]
    postcode: Optional[str]
    is_active: bool
    topology_version: int
    notes: Optional[str]
