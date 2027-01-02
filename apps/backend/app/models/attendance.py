"""Sevadar attendance — a presence window linked to the SEVADAR.

Legacy attendance hung off a seva (``attandancemgmt_attendance.seva_id``). Here
it is linked directly to the sevadar, so a person's attendance history is a
first-class fact independent of any single seva. ``seva_area_id`` is retained
only as optional context ("what they were doing"), never the primary link.
"""

from datetime import date, datetime
from enum import Enum
from typing import Optional

from sqlalchemy import Index, false
from sqlmodel import Field, SQLModel

from app.core.time import UTCDateTime, utc_now
from app.models.base import AuditBase


class AttendanceSource(str, Enum):
    MANUAL = "MANUAL"  # recorded by hand in the UI
    QR = "QR"  # captured via a QR check-in
    LEGACY = "LEGACY"  # migrated from the legacy attendance register
    IMPORT = "IMPORT"  # published from immutable attendance intake


class AttendanceCaptureMethod(str, Enum):
    CARD_SCAN = "CARD_SCAN"
    MANUAL_ENTRY = "MANUAL_ENTRY"
    IMPORT = "IMPORT"
    # v1 rows loaded by v1's own initial_migration script. The column holds 16 characters.
    LEGACY_INITIAL = "LEGACY_INITIAL"


class AttendanceProvenanceConfidence(str, Enum):
    CONFIRMED = "CONFIRMED"
    LIKELY = "LIKELY"
    UNKNOWN = "UNKNOWN"


class SevadarAttendance(AuditBase, table=True):
    __tablename__ = "sevadar_attendance"
    # Open-session uniqueness is migration-managed because MySQL needs a
    # generated key while SQLite/PostgreSQL use a partial index.
    __table_args__ = (Index("ix_sevadar_attendance_business_day", "business_day"),)

    sevadar_id: str = Field(foreign_key="sevadar.id", max_length=36, nullable=False, index=True)
    # Ops centre where attendance was recorded (home or active placement centre).
    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    # Optional context only — which seva area this attendance was for. Nullable;
    # historic rows leave it unset, check-ins may stamp the sevadar's active area.
    seva_area_id: Optional[str] = Field(
        default=None, foreign_key="seva_area.id", max_length=36, nullable=True
    )
    scheduled_time: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
    start_time: Optional[datetime] = Field(
        default=None, sa_type=UTCDateTime, nullable=True, index=True
    )
    business_day: Optional[date] = Field(default=None, nullable=True)
    event_time: Optional[datetime] = Field(
        default=None, sa_type=UTCDateTime, nullable=True, index=True
    )
    event_end_time: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
    end_time: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
    source: AttendanceSource = Field(default=AttendanceSource.MANUAL, nullable=False)
    capture_method: AttendanceCaptureMethod = Field(
        default=AttendanceCaptureMethod.MANUAL_ENTRY, max_length=16, nullable=False
    )
    provenance_confidence: AttendanceProvenanceConfidence = Field(
        default=AttendanceProvenanceConfidence.CONFIRMED, max_length=9, nullable=False
    )
    recorded_at: datetime = Field(
        default_factory=utc_now, sa_type=UTCDateTime, nullable=False, index=True
    )
    card_reference: Optional[str] = Field(default=None, max_length=128, nullable=True)
    import_batch_id: Optional[str] = Field(default=None, max_length=36, nullable=True)
    source_issuer: Optional[str] = Field(default=None, max_length=128, nullable=True, index=True)
    logical_event_key: Optional[str] = Field(
        default=None, max_length=255, nullable=True, index=True
    )
    manual_reason: Optional[str] = Field(default=None, max_length=500, nullable=True)
    void_reason: Optional[str] = Field(default=None, max_length=500, nullable=True)
    superseded_by_id: Optional[str] = Field(
        default=None, foreign_key="sevadar_attendance.id", max_length=36, nullable=True
    )
    corrects_attendance_id: Optional[str] = Field(
        default=None, foreign_key="sevadar_attendance.id", max_length=36, nullable=True
    )
    deleted_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
    # Manual entry for a day before the centre's day it was saved or sent for approval.
    # A correction copies it from the row it replaces. The day limit plays no part.
    back_dated: bool = Field(
        default=False, nullable=False, sa_column_kwargs={"server_default": false()}
    )


# ---------------------------------------------------------------------------
# API schemas
# ---------------------------------------------------------------------------


class AttendanceRecord(SQLModel):
    """One attendance row (read shape)."""

    id: str
    sevadar_id: str
    seva_area: Optional[str] = None  # resolved area name, for display
    scheduled_time: Optional[datetime] = None
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
    event_time: Optional[datetime] = None
    event_end_time: Optional[datetime] = None
    business_day: Optional[date] = None
    duration_minutes: Optional[int] = None
    source: AttendanceSource
    capture_method: AttendanceCaptureMethod
    provenance_confidence: AttendanceProvenanceConfidence
    recorded_at: datetime
    card_reference: Optional[str] = None
    import_batch_id: Optional[str] = None
    logical_event_key: Optional[str] = None
    manual_reason: Optional[str] = None
    back_dated: bool = False
    modified: bool = False


class AttendanceSummary(SQLModel):
    """Roll-up across a sevadar's attendance."""

    total_sessions: int = 0
    last_attended: Optional[datetime] = None
    sessions_this_year: int = 0
    first_attended: Optional[datetime] = None


class AttendanceListResponse(SQLModel):
    total: int
    summary: AttendanceSummary
    items: list[AttendanceRecord]


class AttendanceCreate(SQLModel):
    """Record manual attendance input for a sevadar."""

    start_time: Optional[datetime] = None  # defaults to now() server-side
    end_time: Optional[datetime] = None
    scheduled_time: Optional[datetime] = None
    seva_area_id: Optional[str] = None
    # Ops centre for the check-in; defaults to home when omitted.
    centre_id: Optional[str] = Field(default=None, max_length=36)
    manual_reason: Optional[str] = Field(default=None, max_length=500)


class AttendanceVoidRequest(SQLModel):
    """Void an attendance row — mandatory reason, append-only audit."""

    reason: str = Field(max_length=500)


class AttendanceCorrectRequest(SQLModel):
    """Supersede an attendance row with corrected times."""

    reason: str = Field(max_length=500)
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None


class AttendanceTodayStatus(SQLModel):
    """Today's check-in state for a sevadar — drives the check-in/out button."""

    status: str  # NONE | CHECKED_IN | CHECKED_OUT
    attendance_id: Optional[str] = None
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None


# ---- Dashboard (aggregated attendance) ----


class MonthCount(SQLModel):
    month: str  # 'YYYY-MM'
    sessions: int


class AreaCount(SQLModel):
    seva_area_id: Optional[str] = None
    name: str  # 'General' when the attendance has no specific area
    sessions: int


class SevadarCount(SQLModel):
    sevadar_id: str
    name: str
    sessions: int  # total over the period
    age: Optional[int] = None
    mobile: Optional[str] = None
    photo_url: Optional[str] = None
    months: dict[str, int] = {}  # 'YYYY-MM' -> sessions that month


class AttendanceDashboard(SQLModel):
    total_sessions: int = 0
    distinct_sevadars: int = 0
    period_from: Optional[date] = None
    period_to: Optional[date] = None
    by_month: list[MonthCount] = []
    by_area: list[AreaCount] = []
    by_sevadar: list[SevadarCount] = []
    categories: list[str] = []  # available seva categories, for the filter
