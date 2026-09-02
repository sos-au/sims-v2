"""Sangat attendance — a manually-entered headcount for one centre on one date.

Migrated from the legacy ``attandancemgmt.Sangat_Attendance`` model, which was
unique on event+date; attendance is now unique per centre and date. Unlike
sevadar attendance this is an aggregate headcount, not a per-person record —
the legacy system never tracked individual congregation attendance, only
totals per zone.
"""

from datetime import date
from typing import Annotated, Optional

from annotated_types import Ge
from pydantic import Field as PydanticField
from pydantic import field_validator
from pydantic.json_schema import SkipJsonSchema
from sqlalchemy import CheckConstraint, UniqueConstraint
from sqlmodel import Field, SQLModel

from app.models.base import AuditBase
from app.models.seva_area import REGULAR_SEVA_EVENT_TYPE_CODE

SANGAT_ATTENDANCE_EVENT_TYPE_CODE = REGULAR_SEVA_EVENT_TYPE_CODE
SANGAT_ATTENDANCE_EVENT_NAME_TOKEN = "satsang"


class SangatAttendance(AuditBase, table=True):
    __tablename__ = "sangat_attendance"
    __table_args__ = (
        UniqueConstraint("centre_id", "attendance_date", name="uq_sangat_attendance_centre_date"),
        CheckConstraint(
            "cars >= 0 AND adults_main_hall >= 0 AND adults_family_area >= 0 "
            "AND children_family_area >= 0 AND children_story_time >= 0 "
            "AND children_life_talk >= 0 AND sangat_in_buses >= 0",
            name="ck_sangat_attendance_counts_non_negative",
        ),
    )

    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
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
    model_config = {"extra": "forbid"}

    centre_id: str
    attendance_date: date
    cars: int = PydanticField(default=0, ge=0)
    adults_main_hall: int = PydanticField(default=0, ge=0)
    adults_family_area: int = PydanticField(default=0, ge=0)
    children_family_area: int = PydanticField(default=0, ge=0)
    children_story_time: int = PydanticField(default=0, ge=0)
    children_life_talk: int = PydanticField(default=0, ge=0)
    sangat_in_buses: int = PydanticField(default=0, ge=0)
    comments: Optional[str] = PydanticField(default=None, max_length=250)


class SangatAttendanceUpdate(SQLModel):
    model_config = {"extra": "forbid"}

    attendance_date: Optional[date] = None
    cars: Annotated[int, Ge(ge=0)] | SkipJsonSchema[None] = PydanticField(default=None)
    adults_main_hall: Annotated[int, Ge(ge=0)] | SkipJsonSchema[None] = PydanticField(default=None)
    adults_family_area: Annotated[int, Ge(ge=0)] | SkipJsonSchema[None] = PydanticField(
        default=None
    )
    children_family_area: Annotated[int, Ge(ge=0)] | SkipJsonSchema[None] = PydanticField(
        default=None
    )
    children_story_time: Annotated[int, Ge(ge=0)] | SkipJsonSchema[None] = PydanticField(
        default=None
    )
    children_life_talk: Annotated[int, Ge(ge=0)] | SkipJsonSchema[None] = PydanticField(
        default=None
    )
    sangat_in_buses: Annotated[int, Ge(ge=0)] | SkipJsonSchema[None] = PydanticField(default=None)
    comments: Optional[str] = PydanticField(default=None, max_length=250)

    @field_validator(
        "cars",
        "adults_main_hall",
        "adults_family_area",
        "children_family_area",
        "children_story_time",
        "children_life_talk",
        "sangat_in_buses",
        mode="before",
    )
    @classmethod
    def reject_null_counts(cls, value: Optional[int]) -> Optional[int]:
        if value is None:
            raise ValueError("Headcount values must be omitted, not null")
        return value


class SangatAttendanceRecord(SQLModel):
    id: str
    centre_id: str
    attendance_date: date
    cars: int = PydanticField(ge=0)
    adults_main_hall: int = PydanticField(ge=0)
    adults_family_area: int = PydanticField(ge=0)
    children_family_area: int = PydanticField(ge=0)
    children_story_time: int = PydanticField(ge=0)
    children_life_talk: int = PydanticField(ge=0)
    sangat_in_buses: int = PydanticField(ge=0)
    # Kept as separate fields rather than derived client-side: preserves the
    # legacy quirk (carried over verbatim from Sangat_Attendance.total_adults())
    # where life-talk children are counted in the adult total, not the child one.
    total_adults: int = PydanticField(ge=0)
    total_children: int = PydanticField(ge=0)
    comments: Optional[str] = None


class SangatAttendanceListResponse(SQLModel):
    total: int
    items: list[SangatAttendanceRecord]
