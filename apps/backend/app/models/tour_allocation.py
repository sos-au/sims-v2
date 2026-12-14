"""Tour allocation drafts and the separately confirmed event-day roster."""

from datetime import date, datetime
from enum import Enum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, PrivateAttr
from pydantic import Field as PydanticField
from sqlalchemy import JSON, CheckConstraint, Column, Index, UniqueConstraint
from sqlalchemy import Enum as SqlEnum
from sqlmodel import Field

from app.core.time import UTCDateTime
from app.models.base import AuditBase
from app.models.seva import SevaRole
from app.models.tour_eoi import TourEoiExistingSevaRead, TourEoiLastTourSevaRead

TourHost = Literal["melbourne", "sydney", "perth"]


# Tour roles are operational roles, but the host event controls the available subset.
TourAllocationRole = SevaRole
STANDARD_TOUR_ROLES = frozenset((SevaRole.SEVADAR, SevaRole.HEAD_SEVADAR, SevaRole.SECOND_INCHARGE))
TOUR_ROLES_BY_HOST: dict[TourHost, frozenset[SevaRole]] = {
    "melbourne": STANDARD_TOUR_ROLES | {SevaRole.THIRD_INCHARGE, SevaRole.SECONDARY},
    "sydney": frozenset(SevaRole),
    "perth": STANDARD_TOUR_ROLES,
}


def _role_column(roles: type[Enum], constraint_name: str) -> Column:
    return Column(
        SqlEnum(
            roles,
            native_enum=False,
            length=32,
            validate_strings=True,
            create_constraint=True,
            name=constraint_name,
        ),
        nullable=False,
        server_default="SEVADAR",
    )


class TourAllocation(AuditBase, table=True):
    __tablename__ = "tour_eoi_allocation"
    __table_args__ = (
        UniqueConstraint("event_id", "submission_id", "target_id", name="uq_tour_alloc_eoi_target"),
        UniqueConstraint("event_id", "sevadar_id", "target_id", name="uq_tour_alloc_person_target"),
        CheckConstraint("version > 0", name="ck_tour_alloc_version"),
    )

    event_id: str = Field(foreign_key="event.id", max_length=36)
    target_id: str = Field(foreign_key="seva_demand.id", max_length=36, index=True)
    sevadar_id: str | None = Field(
        default=None, foreign_key="sevadar.id", ondelete="SET NULL", max_length=36
    )
    # Distinguish a permanently removed SIMS person from a not-yet-linked EOI.
    person_pinned: bool = Field(default=False)
    identity_hash: str | None = Field(default=None, max_length=64)
    # Preserve the original source/reference across resubmissions or mirror deletion.
    source_location_slug: str | None = Field(default=None, max_length=64)
    verified_reference_hash: str | None = Field(default=None, max_length=64)
    # Seal the first identity learned by sync without violating the linked FK
    # unique constraints when preexisting drafts now need human reconciliation.
    observed_person_hash: str | None = Field(default=None, max_length=64)
    source_centre_id: str = Field(foreign_key="centre.id", max_length=36)
    # Do not FK to ephemeral mirror rows: sync can remove a submission, but must
    # not silently delete a planner's work or reassign it to another submission.
    submission_id: str = Field(max_length=36)
    notes: str = Field(default="", max_length=500)
    role: TourAllocationRole = Field(
        default=TourAllocationRole.SEVADAR,
        sa_column=_role_column(TourAllocationRole, "ck_tour_alloc_role"),
    )
    version: int = Field(default=1)
    # Planner review only. Never used to change EOIs, capacity or published seva.
    reviewed_availability: dict[str, bool] | None = Field(
        default=None, sa_column=Column(JSON(none_as_null=True), nullable=True)
    )
    # Per-allocation reconfirmation; NULL means the area lead has not answered.
    reviewed_tour_available: bool | None = Field(default=None)
    # Shared with area leads in their workbook; never seed from internal notes.
    reviewed_comment: str | None = Field(default=None, max_length=500)


class TourEventSevaDay(AuditBase, table=True):
    """An explicitly confirmed place, pinned independently of editable/ephemeral source rows."""

    __tablename__ = "tour_event_seva_day"
    __table_args__ = (
        Index("ix_tour_day_event_date", "event_id", "service_date"),
        UniqueConstraint(
            "event_id",
            "seva_area_id",
            "submission_id",
            "service_date",
            name="uq_tour_day_submission",
        ),
        UniqueConstraint(
            "event_id", "seva_area_id", "sevadar_id", "service_date", name="uq_tour_day_person"
        ),
        UniqueConstraint(
            "event_id",
            "seva_area_id",
            "verified_reference_hash",
            "service_date",
            name="uq_tour_day_reference",
        ),
        CheckConstraint(
            "seva_id IS NULL OR sevadar_id IS NOT NULL", name="ck_tour_day_seva_person"
        ),
    )

    # These are provenance references, not cascading FKs to drafts/the feed mirror.
    allocation_id: str = Field(max_length=36)
    submission_id: str = Field(max_length=36)
    source_location_slug: str = Field(max_length=64)
    identity_hash: str | None = Field(default=None, max_length=64)
    verified_reference_hash: str | None = Field(default=None, max_length=64)
    display_name: str = Field(max_length=300)
    area_label: str = Field(max_length=1024)
    # 0158 could reuse an existing operational assignment with any historical SevaRole.
    role: SevaRole = Field(
        default=SevaRole.SEVADAR, sa_column=_role_column(SevaRole, "ck_tour_day_role")
    )
    event_id: str = Field(foreign_key="event.id", max_length=36)
    seva_area_id: str = Field(foreign_key="seva_area.id", max_length=36)
    service_date: date
    # A visitor without a home/placement at this host does not get a fabricated Seva record.
    sevadar_id: str | None = Field(default=None, foreign_key="sevadar.id", max_length=36)
    seva_id: str | None = Field(default=None, foreign_key="seva.id", max_length=36, index=True)


Ref = Annotated[str, PydanticField(min_length=1, max_length=36)]


class TourAllocationContact(AuditBase, table=True):
    """Planner-only, locally supplied contact details; never feed or profile data."""

    __tablename__ = "tour_allocation_contact"
    __table_args__ = (
        UniqueConstraint("submission_id", name="uq_tour_contact_submission"),
        UniqueConstraint(
            "confirmed_host", "confirmed_sevadar_id", name="uq_tour_contact_host_person"
        ),
    )

    submission_id: str = Field(
        foreign_key="tour_eoi_submission.id", ondelete="CASCADE", max_length=36
    )
    identity_hash: str = Field(max_length=64)
    first_name: str | None = Field(default=None, max_length=150)
    last_name: str | None = Field(default=None, max_length=150)
    phone_number: str | None = Field(default=None, max_length=48)
    # Planner-only reconciliation. Never written into the source mirror or the SIMS profile.
    confirmed_host: str | None = Field(default=None, max_length=16)
    confirmed_sevadar_id: str | None = Field(
        default=None, foreign_key="sevadar.id", ondelete="SET NULL", max_length=36
    )
    # Keep a non-identifying reservation for any pre-existing EOI-only placement if the
    # evidence changes or the profile disappears. Never silently transfer such a draft.
    last_confirmed_person_hash: str | None = Field(default=None, max_length=64)
    last_confirmed_at: datetime | None = Field(default=None, sa_type=UTCDateTime)


class TourContactRow(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str
    location: str
    first_name: str = ""
    last_name: str = ""
    phone_number: str = ""


class TourContactImport(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    location: str = PydanticField(min_length=1, max_length=64)
    rows: list[TourContactRow] = PydanticField(min_length=1, max_length=5000)


class TourContactIssue(BaseModel):
    row: int
    reason: str


class TourContactImportResult(BaseModel):
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    skipped: int = 0
    issues: list[TourContactIssue] = PydanticField(default_factory=list)


class _TargetInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_id: Ref
    notes: str = PydanticField(default="", max_length=500)


class TourAllocationCreate(_TargetInput):
    submission_id: Ref
    role: TourAllocationRole = TourAllocationRole.SEVADAR


class TourAllocationBulkCreate(_TargetInput):
    submission_ids: list[Ref] = PydanticField(min_length=1, max_length=100)
    role: TourAllocationRole = TourAllocationRole.SEVADAR


class TourAllocationVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Ref
    version: int = PydanticField(ge=1)


class TourAllocationBulkRemove(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_id: Ref
    assignments: list[TourAllocationVersion] = PydanticField(min_length=1, max_length=100)


class TourAllocationUpdate(_TargetInput):
    version: int = PydanticField(ge=1)
    role: TourAllocationRole | None = None  # Old clients omit this field; preserve the saved role.


class TourAllocationEvent(BaseModel):
    id: str
    name: str
    archived: bool
    start_date: date | None = None
    end_date: date | None = None


class TourAllocationStarted(BaseModel):
    host: TourHost
    event_id: str
    event_name: str
    placement_count: int
    area_count: int


class TourAllocationTarget(BaseModel):
    id: str
    label: str
    sub_area_name: str | None = None
    required_count: int
    assigned_count: int
    notes: str | None = None


class TourSevaHistoryEntry(BaseModel):
    year: int
    area: str | None
    sub_areas: list[str] = PydanticField(
        default_factory=list,
        description="Distinct recorded sub-areas under this area in this year.",
    )


AllocationAttendance = Annotated[
    int | None,
    PydanticField(
        description="Distinct attendance days in the selected period (last 12 months by default). "
        "Zero requires earlier dated attendance; null means no readable attendance evidence "
        "is available by the end of the period."
    ),
]
AllocationCurrentSeva = Annotated[
    list[TourEoiExistingSevaRead] | None,
    PydanticField(description="Current SIMS seva; null when the profile could not be assessed."),
]
TourSevaHistory = Annotated[
    list[TourSevaHistoryEntry] | None,
    PydanticField(
        description="Master Tour areas in the two calendar years before the selected event, "
        "newest year first. Null when the profile or selected event year is unavailable."
    ),
]


class TourAllocationCandidate(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    sevadar_id: str | None
    profile_centre_id: str | None = PydanticField(
        default=None, description="SIMS profile home centre; present only when readable."
    )
    identity_mode: Literal["verified", "guest"]
    submission_id: str
    display_name: str
    first_name: str | None = None
    last_name: str | None = None
    phone_number: str | None = None
    source_centre_id: str
    source_centre_name: str
    source_location_slug: str | None = None
    availability: str
    unavailable_dates: list[str] | None
    available_dates: list[date] = PydanticField(
        default_factory=list,
        description="Dates the applicant's own EOI confirms as available for the selected event.",
    )
    external_reference_id: str | None
    age: int | None = PydanticField(
        default=None, description="Age reached this calendar year, from a readable SIMS profile."
    )
    gender: Literal["M", "F"] | None = PydanticField(
        default=None, description="Recorded SIMS gender; null when unknown or not readable."
    )
    attendance_12m: AllocationAttendance = None
    existing_seva: AllocationCurrentSeva = None
    last_tour_seva: TourEoiLastTourSevaRead | None = None
    last_tour_areas: list[str | None] = PydanticField(default_factory=list)
    tour_seva_history: TourSevaHistory = None
    photo_url: str | None = None


class TourAllocationRead(BaseModel):
    # Internal enrichment key: the public sevadar_id may be a historical reservation.
    _photo_profile_id: str | None = PrivateAttr(default=None)

    id: str
    submission_id: str
    sevadar_id: str | None
    display_name: str
    source_centre_name: str
    source_location_slug: str | None = None
    target_id: str
    target_label: str
    sub_area_name: str | None = None
    role: TourAllocationRole
    notes: str
    version: int
    reviewed_availability: dict[str, bool] | None = None
    reviewed_tour_available: bool | None = None
    reviewed_comment: str | None = PydanticField(default=None, max_length=500)
    eligible: bool
    photo_url: str | None = None
    attendance_12m: AllocationAttendance = None
    existing_seva: AllocationCurrentSeva = None
    last_tour_seva: TourEoiLastTourSevaRead | None = None
    last_tour_areas: list[str | None] = PydanticField(default_factory=list)
    tour_seva_history: TourSevaHistory = None


class TourAllocationSetup(BaseModel):
    """Public-to-planners event metadata, without any applicant data."""

    configured_sources: list[str]
    guest_feed_enabled: bool
    events: list[TourAllocationEvent]
    event_id: str | None


class TourAllocationWorkspace(TourAllocationSetup):
    can_review_availability: bool = False
    can_publish_event_seva: bool = False
    availability_dates: list[date] = PydanticField(
        default_factory=list,
        description="Dates offered on the current allocation roster's EOI forms for this event.",
    )
    targets: list[TourAllocationTarget]
    candidates: list[TourAllocationCandidate]
    assignments: list[TourAllocationRead]
