"""Sangat attendance — a manually-entered headcount for one event on one date.

Migrated from the legacy ``attandancemgmt.Sangat_Attendance`` model (unique on
event+date). Unlike sevadar attendance this is an aggregate headcount, not a
per-person record — the legacy system never tracked individual congregation
attendance, only totals per zone.
"""

from datetime import date
from typing import Optional

from sqlmodel import Field, SQLModel

from app.models.base import AuditBase


class SangatAttendance(AuditBase, table=True):
    __tablename__ = "sangat_attendance"

    event_id: str = Field(foreign_key="event.id", max_length=36, nullable=False, index=True)
    attendance_date: date = Field(nullable=False, index=True)
    cars: int = Field(default=0, nullable=False)
    adults_main_hall: int = Field(default=0, nullable=False)
    adults_family_area: int = Field(default=0, nullable=False)
    children_family_area: int = Field(default=0, nullable=False)
    children_story_time: int = Field(default=0, nullable=False)
    children_life_talk: int = Field(default=0, nullable=False)
    sangat_in_buses: int = Field(default=0, nullable=False)
    comments: Optional[str] = Field(default=None, max_length=250, nullable=True)


# ---------------------------------------------------------------------------
# API schemas
# ---------------------------------------------------------------------------


class SangatAttendanceCreate(SQLModel):
    event_id: str
    attendance_date: date
    cars: int = 0
    adults_main_hall: int = 0
    adults_family_area: int = 0
    children_family_area: int = 0
    children_story_time: int = 0
    children_life_talk: int = 0
    sangat_in_buses: int = 0
    comments: Optional[str] = None


class SangatAttendanceUpdate(SQLModel):
    attendance_date: Optional[date] = None
    cars: Optional[int] = None
    adults_main_hall: Optional[int] = None
    adults_family_area: Optional[int] = None
    children_family_area: Optional[int] = None
    children_story_time: Optional[int] = None
    children_life_talk: Optional[int] = None
    sangat_in_buses: Optional[int] = None
    comments: Optional[str] = None


class SangatAttendanceRecord(SQLModel):
    id: str
    event_id: str
    event_name: str
    centre_id: str
    attendance_date: date
    cars: int
    adults_main_hall: int
    adults_family_area: int
    children_family_area: int
    children_story_time: int
    children_life_talk: int
    sangat_in_buses: int
    # Kept as separate fields rather than derived client-side: preserves the
    # legacy quirk (carried over verbatim from Sangat_Attendance.total_adults())
    # where life-talk children are counted in the adult total, not the child one.
    total_adults: int
    total_children: int
    comments: Optional[str] = None


class SangatAttendanceListResponse(SQLModel):
    total: int
    items: list[SangatAttendanceRecord]
