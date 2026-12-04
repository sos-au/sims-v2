"""API shapes for explicitly applying a saved tour plan to an event's roster."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.seva import SevaRole
from app.models.tour_allocation import TourAllocationRole


class TourEventSevaDates(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dates: list[date] = Field(min_length=1, max_length=31)

    @field_validator("dates")
    @classmethod
    def distinct_dates(cls, dates: list[date]) -> list[date]:
        if len(set(dates)) != len(dates):
            raise ValueError("Select each event date only once.")
        return sorted(dates)


class TourEventSevaConfirm(TourEventSevaDates):
    preview_token: str = Field(pattern=r"^[a-f0-9]{64}$")
    confirm_replacements: bool = False


class TourEventSevaSkippedDate(BaseModel):
    date: date
    reason: str


class TourEventSevaReplacement(BaseModel):
    date: date
    previous_area_label: str


class TourEventSevaPreviewRow(BaseModel):
    allocation_id: str
    display_name: str
    area_label: str
    role: TourAllocationRole
    ready_dates: list[date]
    already_assigned_dates: list[date]
    skipped_dates: list[TourEventSevaSkippedDate]
    replacements: list[TourEventSevaReplacement] = Field(default_factory=list)


class TourEventSevaPreview(BaseModel):
    preview_token: str
    dates: list[date]
    rows: list[TourEventSevaPreviewRow]
    ready_count: int
    already_assigned_count: int
    skipped_count: int


class TourEventSevaResult(BaseModel):
    created_count: int
    already_assigned_count: int
    skipped_count: int
    replaced_count: int = 0


class TourEventSevaRosterItem(BaseModel):
    id: str
    display_name: str
    source_location_slug: str | None
    seva_area_label: str
    # Historical rows may refer to operational roles that are not selectable
    # when drafting a new tour allocation.
    role: SevaRole
    service_date: date
    assignment_kind: Literal["profile", "event_only"]
    needs_review: bool = False


class TourEventSevaRoster(BaseModel):
    total: int
    items: list[TourEventSevaRosterItem]
