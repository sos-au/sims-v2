"""SevaArea — self-referencing hierarchy: category > area > sub-area.

Also contains EventType and Event models since they are tightly coupled.
"""

from datetime import date
from typing import Literal, Optional

from pydantic import ConfigDict, field_validator, model_validator
from pydantic.json_schema import SkipJsonSchema
from sqlalchemy import UniqueConstraint
from sqlmodel import Field, Relationship, SQLModel

from app.models.base import AuditBase

# ---------------------------------------------------------------------------
# EventType
# ---------------------------------------------------------------------------
REGULAR_SEVA_EVENT_TYPE_CODE = "regular_seva"
MASTER_TOUR_EVENT_TYPE_CODE = "master_tour"


class EventType(AuditBase, table=True):
    __tablename__ = "event_type"

    code: str = Field(max_length=120, unique=True, nullable=False, index=True)
    name: str = Field(max_length=100, nullable=False)
    is_active: bool = Field(default=True, nullable=False)

    # Relationships
    seva_areas: list["SevaArea"] = Relationship(back_populates="event_type")
    events: list["Event"] = Relationship(back_populates="event_type")


# ---------------------------------------------------------------------------
# SevaArea
# ---------------------------------------------------------------------------


class SevaArea(AuditBase, table=True):
    __tablename__ = "seva_area"
    __table_args__ = (
        UniqueConstraint("parent_centre_id", "code", name="uq_seva_area_parent_code"),
    )

    parent_centre_id: str = Field(
        foreign_key="centre.id", max_length=36, nullable=False, index=True
    )
    parent_id: Optional[str] = Field(
        default=None, foreign_key="seva_area.id", max_length=36, nullable=True, index=True
    )
    event_type_id: str = Field(
        foreign_key="event_type.id", max_length=36, nullable=False, index=True
    )
    name: str = Field(max_length=100, nullable=False)
    code: str = Field(max_length=120, nullable=False, index=True)
    depth: int = Field(default=0, nullable=False)
    sort_order: int = Field(default=0, nullable=False)
    is_active: bool = Field(default=True, nullable=False)

    event_type: Optional[EventType] = Relationship(back_populates="seva_areas")
    parent: Optional["SevaArea"] = Relationship(
        back_populates="children",
        sa_relationship_kwargs={"remote_side": "SevaArea.id"},
    )
    children: list["SevaArea"] = Relationship(
        back_populates="parent",
        sa_relationship_kwargs={"lazy": "selectin"},
    )


# ---------------------------------------------------------------------------
# Event
# ---------------------------------------------------------------------------


class Event(AuditBase, table=True):
    __tablename__ = "event"

    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    event_type_id: str = Field(
        foreign_key="event_type.id", max_length=36, nullable=False, index=True
    )
    name: str = Field(max_length=200, nullable=False)
    start_date: Optional[date] = Field(default=None, nullable=True)
    end_date: Optional[date] = Field(default=None, nullable=True)
    is_active: bool = Field(default=True, nullable=False)
    notes: Optional[str] = Field(default=None, nullable=True)

    # Relationships
    event_type: Optional[EventType] = Relationship(back_populates="events")
    seva_assignments: list["Seva"] = Relationship(back_populates="event")  # noqa: F821


# ---------------------------------------------------------------------------
# API schemas
# ---------------------------------------------------------------------------


class SevaAreaRead(SQLModel):
    id: str
    parent_centre_id: str
    parent_id: Optional[str]
    event_type_id: str
    name: str
    code: str = Field(min_length=1, max_length=120)
    depth: int
    sort_order: int
    is_active: bool
    children: list["SevaAreaRead"] = []


SevaAreaRead.model_rebuild()


class SevaAreaCreate(SQLModel):
    model_config = ConfigDict(extra="forbid")

    parent_centre_id: Optional[str] = Field(default=None, max_length=36)
    parent_id: Optional[str] = Field(default=None, max_length=36)
    event_type_id: Optional[str] = Field(default=None, max_length=36)
    name: str = Field(min_length=1, max_length=100)
    sort_order: Optional[int] = Field(default=None, ge=0)


class SevaAreaUpdate(SQLModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    is_active: Optional[bool] = None
    parent_id: Optional[str] = Field(default=None, max_length=36)
    sort_order: Optional[int] = Field(default=None, ge=0)
    reorder: Optional[Literal["up", "down"]] = None


class EventTypeRead(SQLModel):
    id: str
    code: str = Field(min_length=1, max_length=120)
    name: str
    is_active: bool


class EventTypeCreate(SQLModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)


class EventTypeUpdate(SQLModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    is_active: Optional[bool] = None


class EventCreate(SQLModel):
    centre_id: str = Field(min_length=1, max_length=36)
    event_type_id: str = Field(min_length=1, max_length=36)
    name: str = Field(min_length=1, max_length=200)
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    notes: Optional[str] = Field(default=None, max_length=2000)

    @field_validator("name")
    @classmethod
    def normalise_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Event name must not be empty")
        return value

    @field_validator("notes")
    @classmethod
    def normalise_notes(cls, value: Optional[str]) -> Optional[str]:
        return value.strip() or None if value is not None else None

    @model_validator(mode="after")
    def validate_dates(self) -> "EventCreate":
        _validate_event_dates(self.start_date, self.end_date)
        return self


class EventUpdate(SQLModel):
    event_type_id: str | SkipJsonSchema[None] = None
    name: str | SkipJsonSchema[None] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    is_active: bool | SkipJsonSchema[None] = None
    notes: Optional[str] = None

    @field_validator("event_type_id")
    @classmethod
    def validate_event_type_id(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and (not value or len(value) > 36):
            raise ValueError("event_type_id must be 1 to 36 characters")
        return value

    @field_validator("name")
    @classmethod
    def normalise_name(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        value = value.strip()
        if not value or len(value) > 200:
            raise ValueError("Event name must be 1 to 200 characters")
        return value

    @field_validator("notes")
    @classmethod
    def normalise_notes(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        value = value.strip()
        if len(value) > 2000:
            raise ValueError("Event notes must not exceed 2000 characters")
        return value or None

    @model_validator(mode="after")
    def validate_dates(self) -> "EventUpdate":
        non_nullable = ("event_type_id", "name", "is_active")
        for field in non_nullable:
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} must not be null")
        _validate_event_dates(self.start_date, self.end_date)
        return self


def _validate_event_dates(start_date: Optional[date], end_date: Optional[date]) -> None:
    if start_date is not None and end_date is not None and end_date < start_date:
        raise ValueError("Event end date must not be before start date")


class EventRead(SQLModel):
    id: str
    centre_id: str
    event_type_id: str
    name: str
    start_date: Optional[date]
    end_date: Optional[date]
    is_active: bool
    notes: Optional[str]
