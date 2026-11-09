"""Seva model — a sevadar's assignment to an event + seva_area."""

from datetime import date, datetime
from enum import Enum
from typing import Optional

from sqlmodel import Field, Relationship, SQLModel

from app.core.time import UTCDateTime
from app.models.base import AuditBase


class SevaRole(str, Enum):
    SEVADAR = "SEVADAR"
    HEAD_SEVADAR = "HEAD_SEVADAR"
    SECOND_INCHARGE = "SECOND_INCHARGE"
    RELIEF_SEVADAR = "RELIEF_SEVADAR"
    ASSISTANT_SECRETARY = "ASSISTANT_SECRETARY"
    TREASURER = "TREASURER"
    CONVENOR = "CONVENOR"
    SECRETARY = "SECRETARY"
    NATIONAL_TREASURER = "NATIONAL_TREASURER"
    CHAIRMAN = "CHAIRMAN"
    REPRESENTATIVE = "REPRESENTATIVE"
    THIRD_INCHARGE = "THIRD_INCHARGE"
    # Tour secondary sevadar roles (legacy SECSEV / SECSEVB / SECSEVA).
    SECONDARY = "SECONDARY"
    SECONDARY_BEFORE = "SECONDARY_BEFORE"
    SECONDARY_AFTER = "SECONDARY_AFTER"


class SevaStatus(str, Enum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    CLOSED = "CLOSED"


class Seva(AuditBase, table=True):
    __tablename__ = "seva"

    sevadar_id: str = Field(foreign_key="sevadar.id", max_length=36, nullable=False, index=True)
    event_id: str = Field(foreign_key="event.id", max_length=36, nullable=False, index=True)
    seva_area_id: str = Field(foreign_key="seva_area.id", max_length=36, nullable=False, index=True)
    role: SevaRole = Field(default=SevaRole.SEVADAR, nullable=False)
    status: SevaStatus = Field(default=SevaStatus.ACTIVE, nullable=False)
    start_date: Optional[date] = Field(default=None, nullable=True)
    end_date: Optional[date] = Field(default=None, nullable=True)
    comments: Optional[str] = Field(default=None, nullable=True)
    deleted_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)

    # Relationships
    sevadar: Optional["Sevadar"] = Relationship(back_populates="seva_assignments")  # noqa: F821
    event: Optional["Event"] = Relationship(back_populates="seva_assignments")  # noqa: F821


# ---------------------------------------------------------------------------
# API schemas
# ---------------------------------------------------------------------------


class SevaCreate(SQLModel):
    sevadar_id: str
    event_id: str
    seva_area_id: str
    role: SevaRole = SevaRole.SEVADAR
    status: SevaStatus = SevaStatus.ACTIVE
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    comments: Optional[str] = None


class SevaRead(SQLModel):
    id: str
    sevadar_id: str
    event_id: str
    seva_area_id: str
    role: SevaRole
    status: SevaStatus
    start_date: Optional[date]
    end_date: Optional[date]
    comments: Optional[str]
