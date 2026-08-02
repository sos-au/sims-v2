"""Master Tour cycle foundation models."""

from datetime import UTC, datetime
from enum import Enum
from typing import Optional

from pydantic import field_validator, model_validator
from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel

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


class TourCycle(AuditBase, table=True):
    __tablename__ = "tour_cycle"
    __table_args__ = (
        UniqueConstraint("centre_id", "cycle_year", name="uq_tour_cycle_centre_year"),
    )

    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    name: str = Field(max_length=200, nullable=False)
    cycle_year: int = Field(nullable=False, index=True)
    eoi_open_at: datetime = Field(nullable=False)
    eoi_close_at: datetime = Field(nullable=False)
    attendance_cutoff_at: datetime = Field(nullable=False)
    status: TourCycleStatus = Field(
        default=TourCycleStatus.DRAFT, max_length=24, nullable=False, index=True
    )
    notes: Optional[str] = Field(default=None, max_length=500, nullable=True)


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
