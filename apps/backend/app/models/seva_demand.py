"""SevaDemand — planned headcount per event and leaf seva area (Decision 029)."""

from datetime import datetime
from typing import Optional

from pydantic import Field as PydanticField
from sqlalchemy import CheckConstraint
from sqlmodel import Field, SQLModel

from app.core.time import UTCDateTime
from app.models.base import AuditBase


class SevaDemand(AuditBase, table=True):
    __tablename__ = "seva_demand"
    __table_args__ = (CheckConstraint("required_count >= 0", name="ck_seva_demand_required_count"),)

    event_id: str = Field(foreign_key="event.id", max_length=36, nullable=False, index=True)
    seva_area_id: str = Field(foreign_key="seva_area.id", max_length=36, nullable=False, index=True)
    required_count: int = Field(nullable=False)
    notes: Optional[str] = Field(default=None, max_length=255, nullable=True)
    deleted_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)


class SevaDemandCreate(SQLModel):
    event_id: str
    seva_area_id: str
    required_count: int = PydanticField(ge=0)
    notes: Optional[str] = PydanticField(default=None, max_length=255)


class SevaDemandUpdate(SQLModel):
    required_count: Optional[int] = PydanticField(default=None, ge=0)
    notes: Optional[str] = PydanticField(default=None, max_length=255)


class SevaDemandListFilters(SQLModel):
    centre_id: Optional[str] = PydanticField(default=None, max_length=36)
    event_id: Optional[str] = PydanticField(default=None, max_length=36)
    limit: int = PydanticField(default=100, ge=1, le=500)
    offset: int = PydanticField(default=0, ge=0, le=100_000)


class SevaDemandRead(SQLModel):
    id: str
    event_id: str
    seva_area_id: str
    required_count: int
    notes: Optional[str]
    centre_id: str
    category_id: Optional[str] = None
    category_name: Optional[str] = None
    area_id: Optional[str] = None
    area_name: Optional[str] = None
    sub_area_id: Optional[str] = None
    sub_area_name: Optional[str] = None
