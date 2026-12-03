"""Tour EOI mirror — one centre's verified tour expressions of interest.

SIMS pulls these read-only from the tour-eoi service (see
:mod:`app.services.tour_eoi_sync`, Decision 038). ``tour_eoi_submission`` is a
mirror keyed by mapped centre, source slug and remote ID. Rows absent from an
authoritative snapshot are removed, or marked unavailable when the removal
guard retains them. Unverified guests never automatically match by name. Besides what is
needed to match a submission to a SIMS sevadar (SIMS v1 sevadar id + initials)
it carries the form answers, keyed by question; ``tour_eoi_question`` mirrors
the form's questions (including retired ones) so the answers can be labelled
and filtered.

``tour_eoi_sync_run`` records every sync attempt (scheduled or manual) so the
UI can show freshness and the scheduled command can back off after failures.

These tables are separate from the signed-bundle capture tables
(``tour_eoi_source`` / ``tour_eoi_bundle`` in :mod:`app.models.tour`).
"""

from datetime import UTC, date, datetime
from enum import Enum
from typing import Annotated, Any, Optional

from pydantic import PlainSerializer
from sqlalchemy import JSON, CheckConstraint, Column, Index, UniqueConstraint
from sqlmodel import Field, SQLModel

from app.core.time import UTCDateTime
from app.models.base import AuditBase


class TourEoiMatchStatus(str, Enum):
    MATCHED = "MATCHED"  # the feed reference identifies one sevadar; initials agree
    CHECK_INITIALS = "CHECK_INITIALS"  # one sevadar, initials disagree
    NOT_FOUND = "NOT_FOUND"  # no sevadar found for the supplied reference
    AMBIGUOUS = "AMBIGUOUS"  # the reference does not identify one person across both ID fields
    INVALID_REFERENCE = "INVALID_REFERENCE"  # no usable identifier


class TourEoiSyncTrigger(str, Enum):
    SCHEDULED = "SCHEDULED"
    MANUAL = "MANUAL"


class TourEoiSyncStatus(str, Enum):
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


class TourEoiSubmission(AuditBase, table=True):
    __tablename__ = "tour_eoi_submission"
    __table_args__ = (
        UniqueConstraint(
            "centre_id", "location_slug", "remote_id", name="uq_teoi_submission_source_id"
        ),
        CheckConstraint(
            "match_status IN ('MATCHED', 'CHECK_INITIALS', 'NOT_FOUND', 'AMBIGUOUS', "
            "'INVALID_REFERENCE')",
            name="ck_tour_eoi_submission_match_status",
        ),
        CheckConstraint(
            "availability IS NULL OR availability IN ('yes', 'partial', 'no')",
            name="ck_tour_eoi_submission_availability",
        ),
    )

    remote_id: str = Field(max_length=36, nullable=False)
    # Unknown for pre-migration rows until their source confirms them in a sync.
    location_slug: str | None = Field(default=None, max_length=64)
    snapshot_present: bool = Field(default=True, nullable=False)
    identity_mode: str = Field(default="verified", max_length=8, nullable=False)
    guest_name: str | None = Field(default=None, max_length=200)
    guest_match_version: int = Field(default=0, nullable=False)
    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    form_id: str = Field(max_length=36, nullable=False)
    external_reference_id: str = Field(max_length=64, nullable=False)
    initials: str = Field(max_length=16, nullable=False)
    access_active: bool = Field(default=True, nullable=False)
    # "yes" | "partial" | "no"; NULL = not recorded.
    availability: Optional[str] = Field(default=None, max_length=16, nullable=True)
    # List of date labels; [] = none unavailable, NULL = not recorded (stored as
    # SQL NULL, not the JSON literal 'null').
    unavailable_dates: Optional[list[str]] = Field(
        default=None, sa_column=Column(JSON(none_as_null=True), nullable=True)
    )
    remote_submitted_at: datetime = Field(sa_type=UTCDateTime, nullable=False)
    remote_updated_at: datetime = Field(sa_type=UTCDateTime, nullable=False)
    # SIMS v1 sevadar id, parsed from external_reference_id when it is a plain number.
    legacy_sevadar_id: Optional[int] = Field(default=None, nullable=True, index=True)
    # Cleared (not blocking) when the matched person is permanently deleted.
    sevadar_id: Optional[str] = Field(
        default=None,
        foreign_key="sevadar.id",
        ondelete="SET NULL",
        max_length=36,
        nullable=True,
        index=True,
    )
    match_status: str = Field(max_length=24, nullable=False)
    # Form answers keyed by remote question id: bool (yes/no), str (choice, text,
    # date) or list[str] (multi-select). NULL = the feed carried no answers.
    answers: Optional[dict[str, Any]] = Field(
        default=None, sa_column=Column(JSON(none_as_null=True), nullable=True)
    )


class TourEoiQuestion(AuditBase, table=True):
    """A question of the centre's EOI form, mirrored by ``remote_id``."""

    __tablename__ = "tour_eoi_question"
    __table_args__ = (
        UniqueConstraint(
            "centre_id", "location_slug", "remote_id", name="uq_teoi_question_source_id"
        ),
    )

    location_slug: str | None = Field(default=None, max_length=64)

    remote_id: str = Field(max_length=36, nullable=False)
    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    form_id: str = Field(max_length=36, nullable=False)
    prompt: str = Field(max_length=500, nullable=False)
    # yes_no | single_select | multi_select | short_text | long_text | date
    question_type: str = Field(max_length=24, nullable=False)
    options: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    position: int = Field(default=0, nullable=False)
    # False once the question is retired (inactive or deleted) on the form.
    active: bool = Field(default=True, nullable=False)


class TourEoiSyncRun(AuditBase, table=True):
    __tablename__ = "tour_eoi_sync_run"
    __table_args__ = (
        Index("ix_tour_eoi_sync_run_status_started", "status", "started_at"),
        CheckConstraint("status IN ('SUCCEEDED', 'FAILED')", name="ck_tour_eoi_sync_run_status"),
    )

    trigger: str = Field(max_length=16, nullable=False)  # TourEoiSyncTrigger
    triggered_by: Optional[str] = Field(default=None, max_length=36, nullable=True)
    status: str = Field(max_length=16, nullable=False)  # TourEoiSyncStatus
    started_at: datetime = Field(sa_type=UTCDateTime, nullable=False)
    finished_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
    fetched: int = Field(default=0, nullable=False)
    created: int = Field(default=0, nullable=False)
    updated: int = Field(default=0, nullable=False)
    removed: int = Field(default=0, nullable=False)
    warning: Optional[str] = Field(default=None, max_length=255, nullable=True)
    error: Optional[str] = Field(default=None, max_length=500, nullable=True)


# ---------------------------------------------------------------------------
# API schemas
# ---------------------------------------------------------------------------


def _utc_z(value: datetime) -> str:
    """UTC instant -> ISO 8601 with an explicit trailing ``Z`` (naive = UTC)."""
    if value.tzinfo is not None:
        value = value.astimezone(UTC).replace(tzinfo=None)
    return value.isoformat() + "Z"


UtcDatetime = Annotated[datetime, PlainSerializer(_utc_z, return_type=str)]


class TourEoiCentreRead(SQLModel):
    id: str
    name: str


class TourEoiRunRead(SQLModel):
    id: str
    trigger: str
    status: str
    started_at: UtcDatetime
    finished_at: Optional[UtcDatetime] = None
    fetched: int
    created: int
    updated: int
    removed: int
    warning: Optional[str] = None
    error: Optional[str] = None


class TourEoiStatusRead(SQLModel):
    configured: bool
    enabled: bool
    interval_minutes: int
    running: bool
    last_run: Optional[TourEoiRunRead] = None
    last_success_at: Optional[UtcDatetime] = None
    consecutive_failures: int
    stale: bool
    next_due_at: Optional[UtcDatetime] = None


class TourEoiExistingSevaRead(SQLModel):
    category: Optional[str] = None
    area: Optional[str] = None
    sub_area: Optional[str] = None
    role: str


class TourEoiQuestionRead(SQLModel):
    """A form question; ``id`` is the tour-eoi question id that answers refer to."""

    id: str
    prompt: str
    question_type: str
    options: list[str]
    position: int
    active: bool


class TourEoiAnswerRead(SQLModel):
    question_id: str
    # bool (yes/no), str (choice, text, date) or list[str] (multi-select).
    value: Any


class TourEoiLastTourSevaRead(SQLModel):
    """The sevadar's most recent master-tour seva."""

    event: str
    year: Optional[int] = None
    category: Optional[str] = None
    area: Optional[str] = None
    sub_area: Optional[str] = None
    role: str


class TourEoiTourSevaRead(TourEoiLastTourSevaRead):
    """One recorded Master Tour assignment or event-only roster day."""

    id: str
    start_date: Optional[date] = None
    end_date: Optional[date] = None


class TourEoiRowSubmissionRead(SQLModel):
    id: str
    external_reference_id: str
    initials: str
    match_status: str
    access_active: bool
    availability: Optional[str] = None
    unavailable_dates: Optional[list[str]] = None
    remote_submitted_at: UtcDatetime
    remote_updated_at: UtcDatetime
    # None = no answers mirrored yet (feed predates answers).
    answers: Optional[list[TourEoiAnswerRead]] = None


class TourEoiSevadarRowRead(SQLModel):
    """One row of the combined list: an active sevadar of the EOI centre (with
    their EOI if any), or an EOI that is not linked to one."""

    key: str
    sevadar_id: Optional[str] = None
    legacy_sevadar_id: Optional[int] = None
    # SIMS details below are null when the person is outside the caller's scope.
    display_name: Optional[str] = None
    # "M" / "F"; age this year from the recorded birth year.
    gender: Optional[str] = None
    age: Optional[int] = None
    # False for an EOI whose person is not an active sevadar of the EOI centre.
    eligible: bool
    sevadar_status: Optional[str] = None
    attendance_12m: Optional[int] = None
    existing_seva: Optional[list[TourEoiExistingSevaRead]] = None
    last_tour_seva: Optional[TourEoiLastTourSevaRead] = None
    tour_seva_history: Optional[list[TourEoiTourSevaRead]] = None
    submission: Optional[TourEoiRowSubmissionRead] = None


class TourEoiSevadarCountsRead(SQLModel):
    """Row counts under every filter except the EOI submitted/not-submitted one."""

    all: int
    submitted: int
    not_submitted: int


class TourEoiSevaAreaOptionRead(SQLModel):
    """A logical operational area available to the Tour EOI filters."""

    category: str
    area: str


class TourEoiSevaSubAreaOptionRead(SQLModel):
    """A sub-area (team) under a logical area, for the Tour EOI sub-area filter."""

    category: str
    area: str
    sub_area: str


class TourEoiAreaCoverageRead(SQLModel):
    """Submission coverage for one logical Satsang area."""

    area: str
    total: int
    submitted: int
    missing: int


class TourEoiSevadarListResponse(SQLModel):
    centre: TourEoiCentreRead
    status: TourEoiStatusRead
    total: int
    counts: TourEoiSevadarCountsRead
    # Which days attendance_12m counts: "all", "saturday" or "sunday" (centre-local day).
    attendance_day: str = "all"
    # The window attendance_12m counts over (the field name predates the period
    # filter): "12m", "6m", "1m" or "custom", from attendance_from to attendance_to
    # inclusive, with attendance_to null for the presets (up to now).
    attendance_period: str = "12m"
    attendance_from: Optional[date] = None
    attendance_to: Optional[date] = None
    questions: list[TourEoiQuestionRead]
    # Area names (category "Master Tour" etc. ignored) for the last-tour filter.
    last_tour_areas: list[str]
    items: list[TourEoiSevadarRowRead]


class TourEoiCoverageResponse(SQLModel):
    centre: TourEoiCentreRead
    status: TourEoiStatusRead
    categories: list[str]
    areas: list[TourEoiSevaAreaOptionRead]
    sub_areas: list[TourEoiSevaSubAreaOptionRead]
    satsang_areas: list[TourEoiAreaCoverageRead]
