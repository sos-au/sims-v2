"""Tour allocation drafts. A plan is not an operational seva assignment."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict
from pydantic import Field as PydanticField
from sqlalchemy import CheckConstraint, UniqueConstraint
from sqlmodel import Field

from app.models.base import AuditBase
from app.models.tour_eoi import TourEoiExistingSevaRead, TourEoiLastTourSevaRead

Kind = Literal["primary", "secondary"]


class TourAllocation(AuditBase, table=True):
    __tablename__ = "tour_eoi_allocation"
    __table_args__ = (
        UniqueConstraint("event_id", "sevadar_id", "kind", name="uq_tour_alloc_person_kind"),
        UniqueConstraint("event_id", "sevadar_id", "target_id", name="uq_tour_alloc_person_target"),
        CheckConstraint("kind IN ('primary','secondary')", name="ck_tour_alloc_kind"),
        CheckConstraint("version > 0", name="ck_tour_alloc_version"),
    )

    event_id: str = Field(foreign_key="event.id", max_length=36)
    target_id: str = Field(foreign_key="seva_demand.id", max_length=36, index=True)
    sevadar_id: str = Field(foreign_key="sevadar.id", ondelete="CASCADE", max_length=36)
    source_centre_id: str = Field(foreign_key="centre.id", max_length=36)
    # Do not FK to ephemeral mirror rows: sync can remove a submission, but must
    # not silently delete a planner's work or reassign it to another submission.
    submission_id: str = Field(max_length=36)
    kind: str = Field(max_length=10)
    notes: str = Field(default="", max_length=500)
    version: int = Field(default=1)


Ref = Annotated[str, PydanticField(min_length=1, max_length=36)]


class _TargetInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_id: Ref
    kind: Kind
    notes: str = PydanticField(default="", max_length=500)


class TourAllocationCreate(_TargetInput):
    sevadar_id: Ref


class TourAllocationBulkCreate(_TargetInput):
    sevadar_ids: list[Ref] = PydanticField(min_length=1, max_length=100)


class TourAllocationUpdate(_TargetInput):
    version: int = PydanticField(ge=1)


class TourAllocationEvent(BaseModel):
    id: str
    name: str
    archived: bool


class TourAllocationTarget(BaseModel):
    id: str
    label: str
    required_count: int
    assigned_count: int


class TourAllocationCandidate(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    sevadar_id: str
    submission_id: str
    display_name: str
    source_centre_id: str
    source_centre_name: str
    availability: str
    unavailable_dates: list[str] | None
    external_reference_id: str
    attendance_12m: int = 0
    existing_seva: list[TourEoiExistingSevaRead] = PydanticField(default_factory=list)
    last_tour_seva: TourEoiLastTourSevaRead | None = None


class TourAllocationRead(BaseModel):
    id: str
    sevadar_id: str
    display_name: str
    source_centre_name: str
    target_id: str
    target_label: str
    kind: Kind
    notes: str
    version: int
    eligible: bool


class TourAllocationWorkspace(BaseModel):
    configured_sources: list[str]
    guest_feed_enabled: bool
    events: list[TourAllocationEvent]
    event_id: str | None
    targets: list[TourAllocationTarget]
    candidates: list[TourAllocationCandidate]
    assignments: list[TourAllocationRead]
