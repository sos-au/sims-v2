"""Waitlist models."""

from datetime import date, datetime
from enum import Enum
from typing import Optional

from pydantic import ConfigDict
from sqlmodel import Field, Relationship, SQLModel, UniqueConstraint

from app.core.time import UTCDateTime
from app.models.base import AuditBase


class WaitlistStatus(str, Enum):
    WAITING = "WAITING"
    CONTACTED = "CONTACTED"
    ACCEPTED = "ACCEPTED"
    DECLINED = "DECLINED"
    REMOVED = "REMOVED"


class TransportMode(str, Enum):
    OWN_CAR = "OWN_CAR"
    PUBLIC = "PUBLIC"
    CARPOOL = "CARPOOL"
    BUS = "BUS"
    OTHER = "OTHER"


class ContactOutcome(str, Enum):
    NO_ANSWER = "NO_ANSWER"
    LEFT_MESSAGE = "LEFT_MESSAGE"
    SPOKE = "SPOKE"
    DECLINED = "DECLINED"
    ACCEPTED = "ACCEPTED"


class ContactMethod(str, Enum):
    CALL = "CALL"
    SMS = "SMS"
    EMAIL = "EMAIL"
    IN_PERSON = "IN_PERSON"


# ---------------------------------------------------------------------------
# WaitlistType
# ---------------------------------------------------------------------------


class WaitlistType(AuditBase, table=True):
    __tablename__ = "waitlist_type"

    code: str = Field(max_length=30, unique=True, nullable=False, index=True)
    name: str = Field(max_length=100, nullable=False)
    centre_id: Optional[str] = Field(
        default=None, foreign_key="centre.id", max_length=36, nullable=True
    )

    # Relationships
    entries: list["WaitlistEntry"] = Relationship(back_populates="waitlist_type")


# ---------------------------------------------------------------------------
# WaitlistEntry
# ---------------------------------------------------------------------------


class WaitlistEntry(AuditBase, table=True):
    __tablename__ = "waitlist_entry"
    __table_args__ = (
        UniqueConstraint("sangat_id", "waitlist_type_id", "centre_id", name="uq_waitlist_entry"),
    )

    sangat_id: str = Field(foreign_key="sangat.id", max_length=36, nullable=False, index=True)
    waitlist_type_id: str = Field(
        foreign_key="waitlist_type.id", max_length=36, nullable=False, index=True
    )
    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    position: int = Field(default=0, nullable=False)
    status: WaitlistStatus = Field(default=WaitlistStatus.WAITING, nullable=False)
    assigned_caller_id: Optional[str] = Field(
        default=None, foreign_key="user.id", max_length=36, nullable=True
    )
    can_reach_on_time: Optional[bool] = Field(default=None, nullable=True)
    wednesday_available: Optional[bool] = Field(default=None, nullable=True)
    transport_mode: Optional[TransportMode] = Field(default=None, nullable=True)
    has_family_dependent: Optional[bool] = Field(default=None, nullable=True)
    family_arrangement: Optional[str] = Field(default=None, nullable=True)
    planned_leave_6m: Optional[bool] = Field(default=None, nullable=True)
    original_waitlisted_at: date = Field(nullable=False)
    revised_waitlisted_at: Optional[date] = Field(default=None, nullable=True)
    revised_by_user_id: Optional[str] = Field(
        default=None, foreign_key="user.id", max_length=36, nullable=True
    )
    is_available: Optional[bool] = Field(default=None, nullable=True)
    notes: Optional[str] = Field(default=None, nullable=True)
    deleted_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
    # When the entry was removed from the waitlist (status -> REMOVED). The row is
    # kept for history; this records when they dropped out of the active waitlist.
    removed_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)

    # Relationships
    waitlist_type: Optional[WaitlistType] = Relationship(back_populates="entries")
    seva_restrictions: list["WaitlistSevaRestriction"] = Relationship(
        back_populates="waitlist_entry"
    )
    contact_attempts: list["WaitlistContactAttempt"] = Relationship(back_populates="waitlist_entry")


# ---------------------------------------------------------------------------
# WaitlistSevaRestriction
# ---------------------------------------------------------------------------


class WaitlistSevaRestriction(AuditBase, table=True):
    __tablename__ = "waitlist_seva_restriction"

    waitlist_entry_id: str = Field(
        foreign_key="waitlist_entry.id", max_length=36, nullable=False, index=True
    )
    seva_area_id: str = Field(foreign_key="seva_area.id", max_length=36, nullable=False, index=True)
    reason: Optional[str] = Field(default=None, nullable=True)

    # Relationships
    waitlist_entry: Optional[WaitlistEntry] = Relationship(back_populates="seva_restrictions")


# ---------------------------------------------------------------------------
# WaitlistContactAttempt
# ---------------------------------------------------------------------------


class WaitlistContactAttempt(AuditBase, table=True):
    __tablename__ = "waitlist_contact_attempt"

    waitlist_entry_id: str = Field(
        foreign_key="waitlist_entry.id", max_length=36, nullable=False, index=True
    )
    attempted_at: datetime = Field(sa_type=UTCDateTime, nullable=False)
    attempted_by: str = Field(foreign_key="user.id", max_length=36, nullable=False)
    method: Optional[ContactMethod] = Field(default=None, nullable=True)
    outcome: Optional[ContactOutcome] = Field(default=None, nullable=True)
    notes: Optional[str] = Field(default=None, nullable=True)

    # Relationships
    waitlist_entry: Optional[WaitlistEntry] = Relationship(back_populates="contact_attempts")


# ---------------------------------------------------------------------------
# API schemas
# ---------------------------------------------------------------------------


class WaitlistEntryCreate(SQLModel):
    model_config = ConfigDict(extra="forbid")

    sangat_id: str
    waitlist_type_id: str
    centre_id: str
    position: int = 0
    original_waitlisted_at: date
    transport_mode: Optional[TransportMode] = None
    wednesday_available: Optional[bool] = None
    notes: Optional[str] = None


class PipelineFields(SQLModel):
    """The three Sevadar fields collected when joining the default waitlist."""

    model_config = ConfigDict(extra="forbid")

    birth_year: Optional[int] = None
    current_occupation: Optional[str] = None
    email: Optional[str] = None


class WaitlistEntryRead(SQLModel):
    id: str
    sangat_id: str
    waitlist_type_id: str
    centre_id: str
    position: int
    status: WaitlistStatus
    can_reach_on_time: Optional[bool]
    wednesday_available: Optional[bool]
    transport_mode: Optional[TransportMode]
    has_family_dependent: Optional[bool]
    original_waitlisted_at: date
    revised_waitlisted_at: Optional[date]
    is_available: Optional[bool]
    notes: Optional[str]
