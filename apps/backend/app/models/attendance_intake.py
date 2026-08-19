"""Temporary attendance subjects — Decision 022 provisional identity (minimal slice)."""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Optional

from sqlalchemy import Index, text
from sqlmodel import Field, SQLModel

from app.core.time import UTCDateTime, utc_now
from app.models.attendance import (
    AttendanceCaptureMethod,
    AttendanceProvenanceConfidence,
    AttendanceSource,
)
from app.models.base import AuditBase


class TemporarySubjectStatus(str, Enum):
    ACTIVE = "ACTIVE"
    LINKED = "LINKED"
    ENDED = "ENDED"


class TemporaryCardStatus(str, Enum):
    ASSIGNED = "ASSIGNED"
    RETURNED = "RETURNED"
    REVOKED = "REVOKED"
    EXPIRED = "EXPIRED"


class TemporaryAttendanceSubject(AuditBase, table=True):
    __tablename__ = "temporary_attendance_subject"
    __table_args__ = (
        Index("ix_temp_subject_centre_status", "centre_id", "status"),
        Index("ix_temp_subject_review_due", "centre_id", "review_due_at"),
    )

    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    first_name: Optional[str] = Field(default=None, max_length=100, nullable=True)
    last_name: Optional[str] = Field(default=None, max_length=255, nullable=True)
    mobile: Optional[str] = Field(default=None, max_length=20, nullable=True)
    email: Optional[str] = Field(default=None, max_length=255, nullable=True)
    status: str = Field(default=TemporarySubjectStatus.ACTIVE.value, max_length=16, nullable=False)
    linked_sevadar_id: Optional[str] = Field(
        default=None, foreign_key="sevadar.id", max_length=36, nullable=True, index=True
    )
    collected_at: datetime = Field(default_factory=utc_now, sa_type=UTCDateTime, nullable=False)
    notes: Optional[str] = Field(default=None, max_length=500, nullable=True)
    source_reference: Optional[str] = Field(default=None, max_length=128, nullable=True)
    assurance_state: str = Field(default="PROVISIONAL", max_length=24, nullable=False)
    review_due_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
    revision: int = Field(default=1, nullable=False)
    purged_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)


class TemporaryCardAssignment(AuditBase, table=True):
    __tablename__ = "temporary_card_assignment"
    __table_args__ = (
        Index("ix_temp_card_centre_code", "centre_id", "display_code"),
        Index("ix_temp_card_active_scope", "centre_id", "status", "expires_at"),
        Index(
            "uq_temp_card_active_subject",
            "temporary_subject_id",
            unique=True,
            sqlite_where=text("status = 'ASSIGNED'"),
            postgresql_where=text("status = 'ASSIGNED'"),
        ),
    )

    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    temporary_subject_id: str = Field(
        foreign_key="temporary_attendance_subject.id", max_length=36, nullable=False, index=True
    )
    display_code: str = Field(max_length=32, nullable=False)
    bearer_digest: str = Field(max_length=64, nullable=False, index=True)
    status: str = Field(default=TemporaryCardStatus.ASSIGNED.value, max_length=16, nullable=False)
    assigned_from: datetime = Field(sa_type=UTCDateTime, nullable=False)
    assigned_to: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
    issuer_namespace: str = Field(default="SIMS", max_length=64, nullable=False)
    event_id: Optional[str] = Field(default=None, max_length=36, nullable=True, index=True)
    session_key: Optional[str] = Field(default=None, max_length=128, nullable=True)
    bearer_nonce_digest: Optional[str] = Field(default=None, max_length=64, nullable=True)
    expires_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
    revision: int = Field(default=1, nullable=False)


class TemporarySubjectAttendance(AuditBase, table=True):
    """Attendance rows for provisional subjects (parallel to sevadar_attendance)."""

    __tablename__ = "temporary_subject_attendance"
    __table_args__ = (
        Index("ix_temp_attendance_business_day", "business_day"),
        Index(
            "uq_temp_attendance_open_day",
            "temporary_subject_id",
            "business_day",
            unique=True,
            sqlite_where=text("deleted_at IS NULL AND event_end_time IS NULL"),
            postgresql_where=text("deleted_at IS NULL AND event_end_time IS NULL"),
        ),
    )

    temporary_subject_id: str = Field(
        foreign_key="temporary_attendance_subject.id", max_length=36, nullable=False, index=True
    )
    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    seva_area_id: Optional[str] = Field(
        default=None, foreign_key="seva_area.id", max_length=36, nullable=True
    )
    start_time: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
    end_time: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
    business_day: Optional[date] = Field(default=None, nullable=True)
    event_time: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
    event_end_time: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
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
    assignment_id: Optional[str] = Field(default=None, max_length=36, nullable=True, index=True)
    import_batch_id: Optional[str] = Field(default=None, max_length=36, nullable=True, index=True)
    source_issuer: Optional[str] = Field(default=None, max_length=128, nullable=True, index=True)
    source_row_reference: Optional[str] = Field(default=None, max_length=128, nullable=True)
    logical_event_key: Optional[str] = Field(
        default=None, max_length=255, nullable=True, index=True
    )
    subject_link_id: Optional[str] = Field(default=None, max_length=36, nullable=True, index=True)
    manual_reason: Optional[str] = Field(default=None, max_length=500, nullable=True)
    deleted_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)


class TemporarySubjectCreate(SQLModel):
    centre_id: str = Field(min_length=1, max_length=36)
    first_name: Optional[str] = Field(default=None, max_length=100)
    last_name: Optional[str] = Field(default=None, max_length=255)
    mobile: Optional[str] = Field(default=None, max_length=20)
    email: Optional[str] = Field(default=None, max_length=255)
    notes: Optional[str] = Field(default=None, max_length=500)
    source_reference: Optional[str] = Field(default=None, max_length=128)


class TemporaryCardIssueRequest(SQLModel):
    centre_id: str = Field(min_length=1, max_length=36)
    check_in: bool = False
    event_id: str = Field(min_length=1, max_length=36)
    session_key: str = Field(min_length=1, max_length=128)
    idempotency_key: str = Field(min_length=16, max_length=128)


class TemporarySubjectRecord(SQLModel):
    id: str
    centre_id: str
    centre_name: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    mobile: Optional[str] = None
    email: Optional[str] = None
    status: TemporarySubjectStatus
    collected_at: datetime
    notes: Optional[str] = None
    active_card_code: Optional[str] = None
    active_card_assignment_id: Optional[str] = None


class TemporarySubjectListResponse(SQLModel):
    items: list[TemporarySubjectRecord]


class TemporaryCardIssueResponse(SQLModel):
    subject: TemporarySubjectRecord
    display_code: str
    bearer_token: str
    attendance_id: Optional[str] = None
    assignment_id: Optional[str] = None
    replayed: bool = False
