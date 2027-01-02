"""Manual attendance that waits for an approver.

A queued entry is never a ``sevadar_attendance`` row, so no count or report
sees it. Approval writes the row and links it through ``attendance_id``. An
approver's own save past the day limit is kept here too, as a DIRECT entry
that is already approved.
"""

from datetime import date, datetime
from enum import Enum
from typing import Optional

import sqlalchemy as sa
from pydantic import field_validator, model_validator
from sqlmodel import Field, SQLModel

from app.core.time import UTCDateTime, utc_now
from app.models.attendance import AttendanceCreate
from app.models.base import AuditBase

REVIEW_REASON_MIN_LENGTH = 5
REVIEW_REASON_MAX_LENGTH = 500
BULK_APPROVE_MAX = 50


class ReviewRoute(str, Enum):
    QUEUED = "QUEUED"
    DIRECT = "DIRECT"


class ReviewStatus(str, Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class AttendanceReviewEntry(AuditBase, table=True):
    __tablename__ = "attendance_review_entry"
    __table_args__ = (
        sa.CheckConstraint(
            "route IN ('QUEUED', 'DIRECT')", name="ck_attendance_review_entry_route"
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'APPROVED', 'REJECTED')",
            name="ck_attendance_review_entry_status",
        ),
        sa.Index("ix_attendance_review_entry_centre_status", "centre_id", "status"),
        sa.Index("ix_attendance_review_entry_requester_status", "requested_by", "status"),
    )

    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False)
    sevadar_id: str = Field(foreign_key="sevadar.id", max_length=36, nullable=False, index=True)
    start_time: datetime = Field(sa_type=UTCDateTime, nullable=False)
    end_time: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
    event_time: datetime = Field(sa_type=UTCDateTime, nullable=False)
    event_end_time: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
    business_day: date = Field(nullable=False)
    seva_area_id: Optional[str] = Field(
        default=None, foreign_key="seva_area.id", max_length=36, nullable=True
    )
    scheduled_time: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
    reason: Optional[str] = Field(default=None, max_length=REVIEW_REASON_MAX_LENGTH, nullable=True)
    days_back: int = Field(nullable=False)
    limit_days: int = Field(nullable=False)
    back_dated: bool = Field(nullable=False)
    over_daily_cap: bool = Field(nullable=False)
    daily_count: int = Field(nullable=False)
    daily_cap: int = Field(nullable=False)
    route: str = Field(max_length=16, nullable=False)
    status: str = Field(max_length=16, nullable=False)
    requested_by: str = Field(foreign_key="user.id", max_length=36, nullable=False)
    requested_at: datetime = Field(default_factory=utc_now, sa_type=UTCDateTime, nullable=False)
    decided_by: Optional[str] = Field(
        default=None, foreign_key="user.id", max_length=36, nullable=True
    )
    decided_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
    decision_note: Optional[str] = Field(
        default=None, max_length=REVIEW_REASON_MAX_LENGTH, nullable=True
    )
    decision_note_shared: bool = Field(
        default=False, nullable=False, sa_column_kwargs={"server_default": sa.false()}
    )
    attendance_id: Optional[str] = Field(
        default=None, foreign_key="sevadar_attendance.id", max_length=36, nullable=True, index=True
    )
    row_version: int = Field(default=1, nullable=False)


class AttendanceReviewCreate(AttendanceCreate):
    """A manual entry sent for approval, with the reason the approver reads."""

    reason: str = Field(min_length=REVIEW_REASON_MIN_LENGTH, max_length=REVIEW_REASON_MAX_LENGTH)

    @field_validator("reason")
    @classmethod
    def _strip_reason(cls, value: str) -> str:
        stripped = value.strip()
        if len(stripped) < REVIEW_REASON_MIN_LENGTH:
            raise ValueError(
                f"Reason for the approver must have at least {REVIEW_REASON_MIN_LENGTH} characters"
            )
        return stripped


class AttendanceReviewEntryRead(SQLModel):
    id: str
    centre_id: str
    sevadar_id: str
    start_time: datetime
    end_time: Optional[datetime] = None
    event_time: datetime
    event_end_time: Optional[datetime] = None
    business_day: date
    seva_area_id: Optional[str] = None
    scheduled_time: Optional[datetime] = None
    reason: Optional[str] = None
    days_back: int
    limit_days: Optional[int] = None
    back_dated: bool
    over_daily_cap: bool
    daily_count: Optional[int] = None
    daily_cap: Optional[int] = None
    route: ReviewRoute
    status: ReviewStatus
    requested_by: str
    requested_at: datetime
    decided_by: Optional[str] = None
    decided_at: Optional[datetime] = None
    decision_note: Optional[str] = None
    decision_note_shared: bool = False
    attendance_id: Optional[str] = None
    row_version: int
    possible_duplicate: bool = False
    sevadar_name: Optional[str] = None
    card_id: Optional[str] = None
    centre_name: Optional[str] = None
    requested_by_name: Optional[str] = None
    decided_by_name: Optional[str] = None


class AttendanceReviewPage(SQLModel):
    items: list[AttendanceReviewEntryRead]
    total: int


class AttendanceReviewCount(SQLModel):
    waiting: int
    queue_on: bool


class AttendanceReviewApprove(SQLModel):
    row_version: int
    note: Optional[str] = Field(default=None, max_length=REVIEW_REASON_MAX_LENGTH)
    share_note: bool = False

    @field_validator("note")
    @classmethod
    def _clean_note(cls, value: Optional[str]) -> Optional[str]:
        stripped = (value or "").strip()
        if not stripped:
            return None
        if not REVIEW_REASON_MIN_LENGTH <= len(stripped) <= REVIEW_REASON_MAX_LENGTH:
            raise ValueError(
                f"Comment must have {REVIEW_REASON_MIN_LENGTH} to {REVIEW_REASON_MAX_LENGTH} "
                "characters"
            )
        return stripped

    @model_validator(mode="after")
    def _share_needs_note(self) -> "AttendanceReviewApprove":
        if self.share_note and self.note is None:
            raise ValueError("Add a comment before you choose to show it to the sender")
        return self


class AttendanceReviewReject(SQLModel):
    row_version: int
    note: str = Field(min_length=REVIEW_REASON_MIN_LENGTH, max_length=REVIEW_REASON_MAX_LENGTH)
    share_note: bool = False

    @field_validator("note")
    @classmethod
    def _strip_note(cls, value: str) -> str:
        stripped = value.strip()
        if len(stripped) < REVIEW_REASON_MIN_LENGTH:
            raise ValueError(f"Note must have at least {REVIEW_REASON_MIN_LENGTH} characters")
        return stripped


class AttendanceReviewBulkItem(SQLModel):
    id: str
    row_version: int


class AttendanceReviewBulkApprove(SQLModel):
    items: list[AttendanceReviewBulkItem] = Field(min_length=1, max_length=BULK_APPROVE_MAX)


class AttendanceReviewBulkResult(SQLModel):
    id: str
    ok: bool
    message: Optional[str] = None


class AttendanceReviewBulkResponse(SQLModel):
    results: list[AttendanceReviewBulkResult]


class AttendanceReviewSettingsBody(SQLModel):
    max_days_back: int = Field(ge=0, le=100)
    max_days_back_enabled: bool
    max_entries_per_day: int = Field(ge=0, le=100)
    max_entries_per_day_enabled: bool
