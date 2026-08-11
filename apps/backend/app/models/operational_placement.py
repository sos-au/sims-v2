"""Sevadar operational placement — ops centre distinct from home sangat centre."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from sqlalchemy import Index
from sqlmodel import Field, SQLModel

from app.core.time import UTCDateTime
from app.models.base import AuditBase


class PlacementStatus(str, Enum):
    ACTIVE = "ACTIVE"
    ENDED = "ENDED"


class SevadarOperationalPlacement(AuditBase, table=True):
    __tablename__ = "sevadar_operational_placement"
    __table_args__ = (Index("ix_sevadar_placement_centre", "centre_id"),)

    sevadar_id: str = Field(foreign_key="sevadar.id", max_length=36, nullable=False, index=True)
    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    status: str = Field(default=PlacementStatus.ACTIVE.value, max_length=16, nullable=False)
    valid_from: datetime = Field(sa_type=UTCDateTime, nullable=False)
    valid_to: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
    reason: Optional[str] = Field(default=None, max_length=255, nullable=True)


class PlacementCreate(SQLModel):
    centre_id: str = Field(min_length=1, max_length=36)
    valid_from: Optional[datetime] = None
    reason: Optional[str] = Field(default=None, max_length=255)


class PlacementRecord(SQLModel):
    id: str
    sevadar_id: str
    centre_id: str
    centre_name: Optional[str] = None
    status: PlacementStatus
    valid_from: datetime
    valid_to: Optional[datetime] = None
    reason: Optional[str] = None


class PlacementListResponse(SQLModel):
    items: list[PlacementRecord]


class PlacementCentreOption(SQLModel):
    id: str
    name: str
