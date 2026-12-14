"""Event-specific Prashad registration. Never creates permanent profiles or seva."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, PrivateAttr, model_validator
from pydantic import Field as Input
from sqlalchemy import JSON, CheckConstraint, Column, UniqueConstraint
from sqlmodel import Field

from app.core.time import UTCDateTime
from app.models.base import AuditBase

Mode = Literal["sevadars_only", "sevadars_and_family"]
Action = Literal[
    "check_in", "distribute", "undo_check_in", "undo_distribution", "reissue", "cancel", "unlink"
]


class PrashadSession(AuditBase, table=True):
    __tablename__ = "prashad_session"
    __table_args__ = (
        UniqueConstraint("event_id", "day", "name", name="uq_prashad_session"),
        CheckConstraint("mode IN ('sevadars_only','sevadars_and_family')", name="ck_prashad_mode"),
    )
    event_id: str = Field(foreign_key="event.id", max_length=36)
    name: str = Field(max_length=100)
    day: date
    mode: str = Field(max_length=24)
    excluded_area_ids: list[str] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False)
    )
    version: int = Field(default=1)


class PrashadRegistration(AuditBase, table=True):
    __tablename__ = "prashad_registration"
    __table_args__ = (
        UniqueConstraint("session_id", "person_key", name="uq_prashad_person"),
        CheckConstraint(
            "received_at IS NULL OR checked_in_at IS NOT NULL", name="ck_prashad_present"
        ),
    )
    session_id: str = Field(foreign_key="prashad_session.id", max_length=36)
    person_key: str = Field(max_length=80)
    sponsor_key: str | None = Field(default=None, max_length=80)
    name: str = Field(max_length=300)
    relationship: str | None = Field(default=None, max_length=50)
    pass_code: str = Field(max_length=64, unique=True)
    checked_in_at: datetime | None = Field(default=None, sa_type=UTCDateTime)
    received_at: datetime | None = Field(default=None, sa_type=UTCDateTime)
    version: int = Field(default=1)


class PrashadArea(BaseModel):
    id: str
    name: str
    parent_id: str | None = None


class AreaExclusions(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    excluded_area_ids: list[str] = Input(max_length=1000)
    version: int = Input(ge=1)


class SessionCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    excluded_area_ids: list[str] = Input(default_factory=list, max_length=1000)
    name: str = Input(min_length=1, max_length=100)
    day: date
    mode: Mode


class SessionInfo(SessionCreate):
    id: str
    version: int


class Attendee(BaseModel):
    _submission_keys: set[str] = PrivateAttr(default_factory=set)
    key: str
    name: str
    areas: list[str]
    age: int | None = Input(
        default=None, description="Age reached in the Prashad event year, when readable."
    )
    gender: Literal["M", "F"] | None = None
    source_centre: str | None = None
    relationship: str | None = None
    sponsor: str | None = None
    registration_id: str | None = None
    checked_in_at: datetime | None = None
    received_at: datetime | None = None
    version: int = 0
    review: bool = False


class PrashadReport(AuditBase, table=True):
    __tablename__ = "prashad_report"
    __table_args__ = (UniqueConstraint("session_id", "name", name="uq_prashad_report_name"),)
    session_id: str = Field(foreign_key="prashad_session.id", max_length=36)
    name: str = Field(max_length=80)
    settings: dict[str, str] = Field(sa_column=Column(JSON, nullable=False))
    version: int = Field(default=1)


ReportGroup = Literal["age", "area", "gender", "kind", "centre", "relationship", "status"]


class PrashadReportSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    group: ReportGroup
    split: ReportGroup | Literal[""]
    population: Literal[
        "Registered",
        "Full roster",
        "Not registered",
        "Yet to arrive",
        "All checked in",
        "Awaiting Prashad",
        "Received",
        "Needs review",
    ]
    area: str = Input(max_length=500)
    age: Literal["", "Under 18", "18–24", "25–29", "30–39", "40–49", "50–59", "60+", "Unknown"]
    gender: Literal["", "Female", "Male", "Unknown"]
    kind: Literal["", "Sevadar", "Family member"]
    centre: str = Input(max_length=100)

    @model_validator(mode="after")
    def distinct_groups(self) -> "PrashadReportSettings":
        if self.group == self.split:
            raise ValueError("Choose two different report groups.")
        return self


class PrashadReportCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Input(min_length=1, max_length=80)
    settings: PrashadReportSettings


class PrashadReportRead(PrashadReportCreate):
    id: str
    version: int = Input(ge=1)


class PrashadRoster(BaseModel):
    session: SessionInfo
    people: list[Attendee]
    reports: list[PrashadReportRead]


Relationship = Literal["Spouse", "Child", "Child’s spouse", "Other"]


class PrashadSevadar(BaseModel):
    sevadar_id: str
    name: str
    centre: str
    number: int | None
    registered: bool
    blocked_reason: str | None


class SevadarFamilyLink(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sevadar_id: str = Input(min_length=1, max_length=36)
    relationship: Relationship


class FamilyGuest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    name: str = Input(min_length=1, max_length=150)
    relationship: Relationship


class RegistrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sponsor: str = Input(min_length=1, max_length=80)
    sevadars: list[SevadarFamilyLink] = Input(default_factory=list, max_length=30)
    guests: list[FamilyGuest] = Input(default_factory=list, max_length=30)


class RegistrationAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    registration_id: str
    version: int = Input(ge=1)
    action: Action


class PassRequest(BaseModel):
    registration_ids: list[str] = Input(min_length=1, max_length=500)


class PrashadPass(BaseModel):
    name: str
    code: str
    kind: Literal["Sevadar", "Family"]


class ScanRequest(BaseModel):
    code: str = Input(min_length=1, max_length=1024)
