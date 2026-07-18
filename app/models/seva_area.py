"""SevaArea — self-referencing hierarchy: category > area > sub-area.

Also contains EventType and Event models since they are tightly coupled.
"""

from datetime import date
from enum import Enum
from typing import Optional

from sqlmodel import Field, Relationship, SQLModel

from app.models.base import AuditBase


# ---------------------------------------------------------------------------
# EventType
# ---------------------------------------------------------------------------


class EventType(AuditBase, table=True):
    __tablename__ = "event_type"

    code: str = Field(max_length=20, unique=True, nullable=False, index=True)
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

    parent_id: Optional[str] = Field(
        default=None, foreign_key="seva_area.id", max_length=36, nullable=True, index=True
    )
    event_type_id: str = Field(
        foreign_key="event_type.id", max_length=36, nullable=False, index=True
    )
    name: str = Field(max_length=100, nullable=False)
    code: str = Field(max_length=30, unique=True, nullable=False, index=True)
    depth: int = Field(default=0, nullable=False)  # 0=category, 1=area, 2=sub-area
    is_active: bool = Field(default=True, nullable=False)

    # Relationships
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
    parent_id: Optional[str]
    event_type_id: str
    name: str
    code: str
    depth: int
    is_active: bool
    children: list["SevaAreaRead"] = []


SevaAreaRead.model_rebuild()


class SevaAreaCreate(SQLModel):
    """Create a new node. ``event_type_id`` is required only for a new
    depth-0 category — a new area/sub-area inherits its parent's event type."""

    parent_id: Optional[str] = None
    event_type_id: Optional[str] = None
    name: str


class SevaAreaUpdate(SQLModel):
    name: Optional[str] = None
    is_active: Optional[bool] = None


class EventTypeRead(SQLModel):
    id: str
    code: str
    name: str
    is_active: bool


class EventCreate(SQLModel):
    centre_id: str
    event_type_id: str
    name: str
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    notes: Optional[str] = None


class EventRead(SQLModel):
    id: str
    centre_id: str
    event_type_id: str
    name: str
    start_date: Optional[date]
    end_date: Optional[date]
    is_active: bool
    notes: Optional[str]
