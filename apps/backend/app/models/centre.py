"""Centre model — represents a physical RSSB centre/satsang location."""

import re
from enum import Enum
from typing import Any, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import field_validator, model_validator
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


class CentreClassification(str, Enum):
    SATSANG = "SATSANG"
    CONSTRUCTION_SITE = "CONSTRUCTION_SITE"


class CentreHierarchyRole(str, Enum):
    PARENT = "PARENT"
    SATELLITE = "SATELLITE"


# Kept for model-only callers while request schemas use separate topology fields.
CentreType = CentreHierarchyRole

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


def _validate_timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("Timezone must be a valid IANA timezone.") from exc
    return value


def _normalise_centre_code(value: str) -> str:
    normalised = value.strip().upper()
    if not normalised:
        raise ValueError("Centre code must not be empty")
    if not re.fullmatch(r"[A-Z0-9_-]{1,10}", normalised):
        raise ValueError("Centre code must contain only letters, numbers, hyphens or underscores")
    return normalised


class Centre(AuditBase, table=True):
    __tablename__ = "centre"
    __table_args__ = (
        CheckConstraint("code = UPPER(code)", name="ck_centre_code_upper"),
        CheckConstraint(
            "duplicate_match_threshold IS NULL OR "
            "(duplicate_match_threshold >= 0 AND duplicate_match_threshold <= 100)",
            name="ck_centre_duplicate_match_threshold_range",
        ),
    )

    name: str = Field(max_length=100, nullable=False)
    code: str = Field(max_length=10, unique=True, nullable=False, index=True)
    state: Optional[AustralianState] = Field(default=None, nullable=True)
    classification: CentreClassification = Field(
        default=CentreClassification.SATSANG, nullable=False
    )
    hierarchy_role: Optional[CentreHierarchyRole] = Field(default=None, nullable=True)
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
    duplicate_match_threshold: Optional[int] = Field(default=None, ge=0, le=100, nullable=True)

    def __init__(self, **data: Any) -> None:
        # Existing model-only code may still construct a hierarchy role under
        # the old name; all API bodies use classification/hierarchy_role.
        legacy_type = data.pop("centre_type", None)
        if legacy_type is not None and "hierarchy_role" not in data:
            data["hierarchy_role"] = legacy_type
        if (
            "hierarchy_role" not in data
            and data.get("classification", CentreClassification.SATSANG)
            == CentreClassification.SATSANG
            and data.get("parent_centre_id") is None
        ):
            data["hierarchy_role"] = CentreHierarchyRole.PARENT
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
    model_config = {"extra": "forbid"}

    name: str
    code: str
    state: Optional[AustralianState] = None
    classification: CentreClassification = CentreClassification.SATSANG
    hierarchy_role: Optional[CentreHierarchyRole] = None
    parent_centre_id: Optional[str] = None
    catalogue_source_centre_id: Optional[str] = None
    timezone: str = "Australia/Melbourne"
    street_address: Optional[str] = None
    suburb: Optional[str] = None
    postcode: Optional[str] = None
    notes: Optional[str] = None

    @field_validator("code")
    @classmethod
    def normalise_code(cls, value: str) -> str:
        return _normalise_centre_code(value)

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        return _validate_timezone(value)

    @model_validator(mode="after")
    def validate_topology_shape(self) -> "CentreCreate":
        _validate_topology_shape(self.classification, self.hierarchy_role, self.parent_centre_id)
        return self

    def __init__(self, **data: Any) -> None:
        if "timezone" not in data and data.get("state") is not None:
            state = getattr(data["state"], "value", data["state"])
            data["timezone"] = _STATE_TIMEZONES.get(state, "Australia/Melbourne")
        super().__init__(**data)


class CentreUpdate(SQLModel):
    model_config = {"extra": "forbid"}

    name: Optional[str] = None
    code: Optional[str] = None
    state: Optional[AustralianState] = None
    classification: Optional[CentreClassification] = None
    hierarchy_role: Optional[CentreHierarchyRole] = None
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

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str | None) -> str:
        if value is None:
            raise ValueError("Timezone must not be null.")
        return _validate_timezone(value)


class CentreDeactivateRequest(SQLModel):
    reason: str = Field(default="Centre deactivated", min_length=1, max_length=255)


class CentreRead(SQLModel):
    id: str
    name: str
    code: str
    state: Optional[AustralianState]
    classification: CentreClassification
    hierarchy_role: Optional[CentreHierarchyRole]
    parent_centre_id: Optional[str]
    timezone: str
    street_address: Optional[str]
    suburb: Optional[str]
    postcode: Optional[str]
    is_active: bool
    topology_version: int
    notes: Optional[str]


def _validate_topology_shape(
    classification: CentreClassification,
    hierarchy_role: CentreHierarchyRole | None,
    parent_centre_id: str | None,
) -> None:
    if classification == CentreClassification.CONSTRUCTION_SITE:
        if hierarchy_role is not None or parent_centre_id is not None:
            raise ValueError("Construction sites must not have a hierarchy role or parent centre.")
        return
    if hierarchy_role is None:
        raise ValueError("Satsang centres require a hierarchy role.")
    if hierarchy_role == CentreHierarchyRole.PARENT and parent_centre_id is not None:
        raise ValueError("Parent centres must not have a parent centre.")
    if hierarchy_role == CentreHierarchyRole.SATELLITE and parent_centre_id is None:
        raise ValueError("Satellite centres require a parent centre.")
