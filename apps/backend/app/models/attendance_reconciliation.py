"""Decision 022 attendance intake, reconciliation and durable bulk state."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from enum import Enum
from typing import Any

from pydantic import Field as PydanticField
from pydantic import field_validator
from sqlalchemy import Column, ForeignKeyConstraint, Index, Text, UniqueConstraint
from sqlmodel import Field, SQLModel

from app.core.time import UTCDateTime, utc_now
from app.models.base import AuditBase

MAX_IMPORT_ROWS = 10_000
MAX_IMPORT_BYTES = 25 * 1024 * 1024
MAX_BULK_ROWS = 5_000
MAX_BULK_CHUNK_ROWS = 250
MAX_BULK_BYTES = 10 * 1024 * 1024
BULK_PREVIEW_TTL = timedelta(minutes=10)


class AttendanceImportBatchStatus(str, Enum):
    RECEIVED = "RECEIVED"
    INVALID = "INVALID"
    READY = "READY"
    PUBLISHED = "PUBLISHED"
    CLOSED = "CLOSED"
    REJECTED = "REJECTED"


class IntakeRecordState(str, Enum):
    RECEIVED = "RECEIVED"
    INVALID = "INVALID"
    UNMATCHED = "UNMATCHED"
    SUGGESTIONS_READY = "SUGGESTIONS_READY"
    MATCHED = "MATCHED"
    TEMPORARY_SUBJECT = "TEMPORARY_SUBJECT"
    NEEDS_INFORMATION = "NEEDS_INFORMATION"
    NOT_A_MATCH = "NOT_A_MATCH"
    PUBLISHED = "PUBLISHED"
    REJECTED = "REJECTED"
    SUPERSEDED = "SUPERSEDED"
    WITHDRAWN = "WITHDRAWN"


class CandidateState(str, Enum):
    SUGGESTED = "SUGGESTED"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    SUPERSEDED = "SUPERSEDED"


class ReconciliationDecisionType(str, Enum):
    MATCHED = "MATCHED"
    TEMPORARY_SUBJECT = "TEMPORARY_SUBJECT"
    NEEDS_INFORMATION = "NEEDS_INFORMATION"
    NOT_A_MATCH = "NOT_A_MATCH"
    REJECTED = "REJECTED"
    UNDO = "UNDO"


class AttendanceSubjectKind(str, Enum):
    PERMANENT = "PERMANENT"
    TEMPORARY = "TEMPORARY"


class AttendanceBulkOperationStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    CANCELLING = "CANCELLING"
    COMPLETED = "COMPLETED"
    COMPLETED_WITH_CONFLICTS = "COMPLETED_WITH_CONFLICTS"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


class AttendanceBulkChunkStatus(str, Enum):
    PENDING = "PENDING"
    LEASED = "LEASED"
    APPLIED = "APPLIED"
    CONFLICT = "CONFLICT"
    CANCELLED = "CANCELLED"


class TemporaryCardTransitionType(str, Enum):
    RETURN = "RETURN"
    REVOKE = "REVOKE"
    EXPIRE = "EXPIRE"


class AttendanceImportBatch(AuditBase, table=True):
    __tablename__ = "attendance_import_batch"
    __table_args__ = (
        UniqueConstraint(
            "centre_id",
            "source_issuer",
            "source_revision",
            name="uq_attendance_import_source_revision",
        ),
        Index("ix_attendance_import_centre_status", "centre_id", "status"),
    )

    source_system: str = Field(max_length=64, nullable=False)
    source_issuer: str = Field(max_length=128, nullable=False)
    source_file_hash: str = Field(max_length=64, nullable=False)
    source_revision: str = Field(max_length=128, nullable=False)
    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False)
    intent: str = Field(max_length=64, nullable=False)
    status: AttendanceImportBatchStatus = Field(nullable=False)
    row_count: int = Field(default=0, nullable=False)
    valid_count: int = Field(default=0, nullable=False)
    invalid_count: int = Field(default=0, nullable=False)
    submitted_at: datetime = Field(default_factory=utc_now, sa_type=UTCDateTime, nullable=False)
    validated_at: datetime | None = Field(default=None, sa_type=UTCDateTime, nullable=True)
    published_at: datetime | None = Field(default=None, sa_type=UTCDateTime, nullable=True)
    closed_at: datetime | None = Field(default=None, sa_type=UTCDateTime, nullable=True)
    actor_user_id: str = Field(foreign_key="user.id", max_length=36, nullable=False)
    manifest_json: str = Field(sa_column=Column(Text, nullable=False))
    row_version: int = Field(default=1, nullable=False)


class AttendanceIntakeRecord(AuditBase, table=True):
    __tablename__ = "attendance_intake_record"
    __table_args__ = (
        UniqueConstraint("id", "centre_id", name="uq_attendance_intake_id_centre"),
        UniqueConstraint("batch_id", "source_row_reference", name="uq_attendance_intake_batch_row"),
        Index("ix_attendance_intake_centre_state", "centre_id", "state"),
        Index("ix_attendance_intake_batch_state", "batch_id", "state"),
    )

    batch_id: str = Field(foreign_key="attendance_import_batch.id", max_length=36, nullable=False)
    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    source_row_reference: str = Field(max_length=128, nullable=False)
    source_revision: str = Field(max_length=128, nullable=False)
    supersedes_record_id: str | None = Field(
        default=None, foreign_key="attendance_intake_record.id", max_length=36, nullable=True
    )
    raw_first_name: str | None = Field(default=None, max_length=100, nullable=True)
    raw_last_name: str | None = Field(default=None, max_length=255, nullable=True)
    raw_mobile: str | None = Field(default=None, max_length=64, nullable=True)
    raw_email: str | None = Field(default=None, max_length=255, nullable=True)
    raw_centre_location: str | None = Field(default=None, max_length=100, nullable=True)
    raw_vaccination_status: str | None = Field(default=None, max_length=64, nullable=True)
    raw_visitor_status: str | None = Field(default=None, max_length=64, nullable=True)
    raw_company_name: str | None = Field(default=None, max_length=255, nullable=True)
    raw_signed_declaration: str | None = Field(default=None, max_length=32, nullable=True)
    normalised_name: str | None = Field(default=None, max_length=356, nullable=True)
    normalised_mobile: str | None = Field(default=None, max_length=32, nullable=True)
    normalised_email: str | None = Field(default=None, max_length=255, nullable=True)
    raw_payload_json: str = Field(sa_column=Column(Text, nullable=False))
    content_hash: str = Field(max_length=64, nullable=False, index=True)
    validation_warnings_json: str = Field(sa_column=Column(Text, nullable=False))
    event_time: datetime | None = Field(default=None, sa_type=UTCDateTime, nullable=True)
    event_end_time: datetime | None = Field(default=None, sa_type=UTCDateTime, nullable=True)
    logical_event_key: str = Field(max_length=255, nullable=False)
    state: IntakeRecordState = Field(nullable=False, index=True)
    row_version: int = Field(default=1, nullable=False)
    current_decision_id: str | None = Field(
        default=None,
        foreign_key="attendance_reconciliation_decision.id",
        max_length=36,
        nullable=True,
    )
    purge_after: datetime | None = Field(default=None, sa_type=UTCDateTime, nullable=True)
    purged_at: datetime | None = Field(default=None, sa_type=UTCDateTime, nullable=True)


class AttendanceMatchCandidate(AuditBase, table=True):
    __tablename__ = "attendance_match_candidate"
    __table_args__ = (
        UniqueConstraint(
            "intake_record_id", "target_kind", "target_id", name="uq_intake_candidate"
        ),
        Index("ix_attendance_candidate_record_score", "intake_record_id", "score"),
    )

    intake_record_id: str = Field(
        foreign_key="attendance_intake_record.id", max_length=36, nullable=False
    )
    target_kind: AttendanceSubjectKind = Field(nullable=False)
    target_id: str = Field(max_length=36, nullable=False)
    score: float = Field(nullable=False)
    signals_json: str = Field(sa_column=Column(Text, nullable=False))
    algorithm_version: str = Field(max_length=32, nullable=False)
    state: CandidateState = Field(default=CandidateState.SUGGESTED, nullable=False)
    generated_at: datetime = Field(default_factory=utc_now, sa_type=UTCDateTime, nullable=False)


class AttendanceReconciliationDecision(AuditBase, table=True):
    __tablename__ = "attendance_reconciliation_decision"
    __table_args__ = (
        UniqueConstraint("decision_key", name="uq_attendance_decision_key"),
        Index("ix_attendance_decision_record", "intake_record_id", "created_at"),
    )

    intake_record_id: str = Field(
        foreign_key="attendance_intake_record.id", max_length=36, nullable=False
    )
    decision: ReconciliationDecisionType = Field(nullable=False)
    target_kind: AttendanceSubjectKind | None = Field(default=None, nullable=True)
    target_id: str | None = Field(default=None, max_length=36, nullable=True)
    expected_row_version: int = Field(nullable=False)
    row_version_after: int = Field(nullable=False)
    decision_key: str = Field(max_length=64, nullable=False)
    payload_hash: str = Field(max_length=64, nullable=False)
    reason: str | None = Field(default=None, max_length=500, nullable=True)
    previous_decision_id: str | None = Field(
        default=None,
        foreign_key="attendance_reconciliation_decision.id",
        max_length=36,
        nullable=True,
    )
    evidence_snapshot_json: str = Field(sa_column=Column(Text, nullable=False))
    actor_user_id: str = Field(foreign_key="user.id", max_length=36, nullable=False)


class AttendanceSubjectLink(AuditBase, table=True):
    __tablename__ = "attendance_subject_link"
    __table_args__ = (
        UniqueConstraint("intake_record_id", name="uq_attendance_subject_link_record"),
        UniqueConstraint(
            "centre_id",
            "source_issuer",
            "logical_event_key",
            name="uq_attendance_subject_link_event",
        ),
        ForeignKeyConstraint(
            ["intake_record_id", "centre_id"],
            ["attendance_intake_record.id", "attendance_intake_record.centre_id"],
            name="fk_attendance_subject_link_record_centre",
        ),
    )

    intake_record_id: str = Field(
        foreign_key="attendance_intake_record.id", max_length=36, nullable=False
    )
    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False, index=True)
    source_issuer: str = Field(max_length=128, nullable=False, index=True)
    logical_event_key: str = Field(max_length=255, nullable=False, index=True)
    attendance_id: str = Field(max_length=36, nullable=False, index=True)
    subject_kind: AttendanceSubjectKind = Field(nullable=False)
    subject_id: str = Field(max_length=36, nullable=False, index=True)
    source_decision_id: str = Field(
        foreign_key="attendance_reconciliation_decision.id", max_length=36, nullable=False
    )
    state: str = Field(default="ACTIVE", max_length=16, nullable=False)
    revision: int = Field(default=1, nullable=False)


class AttendanceBulkOperation(AuditBase, table=True):
    __tablename__ = "attendance_bulk_operation"
    __table_args__ = (
        UniqueConstraint(
            "centre_id", "idempotency_key_digest", name="uq_attendance_bulk_operation"
        ),
        Index("ix_attendance_bulk_centre_status", "centre_id", "status"),
    )

    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False)
    actor_user_id: str = Field(foreign_key="user.id", max_length=36, nullable=False)
    status: AttendanceBulkOperationStatus = Field(nullable=False)
    idempotency_key_digest: str = Field(max_length=64, nullable=False)
    payload_hash: str = Field(max_length=64, nullable=False)
    selection_json: str = Field(sa_column=Column(Text, nullable=False))
    reason: str = Field(max_length=500, nullable=False)
    expires_at: datetime = Field(sa_type=UTCDateTime, nullable=False)
    fence: int = Field(default=1, nullable=False)
    result_json: str | None = Field(default=None, sa_column=Column(Text, nullable=True))


class AttendanceBulkChunk(AuditBase, table=True):
    __tablename__ = "attendance_bulk_chunk"
    __table_args__ = (
        UniqueConstraint("operation_id", "chunk_number", name="uq_attendance_bulk_chunk"),
    )

    operation_id: str = Field(
        foreign_key="attendance_bulk_operation.id", max_length=36, nullable=False, index=True
    )
    chunk_number: int = Field(nullable=False)
    row_ids_json: str = Field(sa_column=Column(Text, nullable=False))
    status: AttendanceBulkChunkStatus = Field(nullable=False)
    lease_owner: str | None = Field(default=None, max_length=128, nullable=True)
    lease_expires_at: datetime | None = Field(default=None, sa_type=UTCDateTime, nullable=True)
    fence: int = Field(default=1, nullable=False)
    outcome_json: str | None = Field(default=None, sa_column=Column(Text, nullable=True))


class TemporaryCardOperation(AuditBase, table=True):
    __tablename__ = "temporary_card_operation"
    __table_args__ = (
        UniqueConstraint(
            "centre_id", "operation_kind", "idempotency_key_digest", name="uq_temp_card_operation"
        ),
    )

    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False)
    operation_kind: str = Field(max_length=32, nullable=False)
    idempotency_key_digest: str = Field(max_length=64, nullable=False)
    payload_hash: str = Field(max_length=64, nullable=False)
    result_json: str = Field(sa_column=Column(Text, nullable=False))
    expires_at: datetime = Field(sa_type=UTCDateTime, nullable=False)


class TemporaryCardTransition(AuditBase, table=True):
    __tablename__ = "temporary_card_transition"
    __table_args__ = (
        UniqueConstraint("assignment_id", "operation_key_digest", name="uq_temp_card_transition"),
    )

    assignment_id: str = Field(
        foreign_key="temporary_card_assignment.id", max_length=36, nullable=False, index=True
    )
    transition: TemporaryCardTransitionType = Field(nullable=False)
    from_status: str = Field(max_length=16, nullable=False)
    to_status: str = Field(max_length=16, nullable=False)
    operation_key_digest: str = Field(max_length=64, nullable=False)
    payload_hash: str = Field(max_length=64, nullable=False)
    actor_user_id: str = Field(foreign_key="user.id", max_length=36, nullable=False)
    result_json: str = Field(sa_column=Column(Text, nullable=False))


class AttendanceImportRow(SQLModel):
    source_row_reference: str = Field(min_length=1, max_length=128)
    first_name: str | None = Field(default=None, max_length=100)
    last_name: str | None = Field(default=None, max_length=255)
    mobile: str | None = Field(default=None, max_length=64)
    email: str | None = Field(default=None, max_length=255)
    centre_location: str | None = Field(default=None, max_length=100)
    vaccination_status: str | None = Field(default=None, max_length=64)
    visitor_status: str | None = Field(default=None, max_length=64)
    company_name: str | None = Field(default=None, max_length=255)
    signed_declaration: str | None = Field(default=None, max_length=32)
    event_time: datetime | None = None
    event_end_time: datetime | None = None
    logical_event_key: str | None = Field(default=None, max_length=255)
    parser_warnings: list[str] = PydanticField(default_factory=list)
    payload: dict[str, Any] = PydanticField(default_factory=dict)


class AttendanceImportBatchCreate(SQLModel):
    centre_id: str = Field(min_length=1, max_length=36)
    source_system: str = Field(min_length=1, max_length=64)
    source_issuer: str = Field(min_length=1, max_length=128)
    source_revision: str = Field(min_length=1, max_length=128)
    intent: str = Field(default="ATTENDANCE", min_length=1, max_length=64)
    rows: list[AttendanceImportRow] = Field(min_length=1, max_length=MAX_IMPORT_ROWS)

    @field_validator("rows")
    @classmethod
    def bound_payload(cls, value: list[AttendanceImportRow]) -> list[AttendanceImportRow]:
        size = len(json.dumps([row.model_dump(mode="json") for row in value]).encode("utf-8"))
        if size > MAX_IMPORT_BYTES:
            raise ValueError("Import exceeds the 25 MiB limit.")
        return value


class AttendanceCsvImportForm(SQLModel):
    centre_id: str = Field(min_length=1, max_length=36)
    source_revision: str = Field(min_length=1, max_length=128)
    source_system: str = Field(default="attendance-csv", min_length=1, max_length=64)
    source_issuer: str = Field(default="attendance-csv", min_length=1, max_length=128)
    intent: str = Field(default="ATTENDANCE", min_length=1, max_length=64)


class AttendanceDecisionCommand(SQLModel):
    expected_row_version: int = Field(ge=1)
    decision: ReconciliationDecisionType
    target_kind: AttendanceSubjectKind | None = None
    target_id: str | None = Field(default=None, max_length=36)
    reason: str | None = Field(default=None, max_length=500)
    idempotency_key: str = Field(min_length=16, max_length=128)


class AttendanceBulkPreviewCommand(SQLModel):
    centre_id: str = Field(min_length=1, max_length=36)
    record_ids: list[str] = Field(min_length=1, max_length=MAX_BULK_ROWS)
    target_kind: AttendanceSubjectKind
    target_id: str = Field(min_length=1, max_length=36)
    reason: str = Field(min_length=1, max_length=500)
    idempotency_key: str = Field(min_length=16, max_length=128)


class AttendanceBulkApplyCommand(SQLModel):
    operation_id: str = Field(min_length=1, max_length=36)
    payload_hash: str = Field(min_length=64, max_length=64)


class TemporaryCardTransitionCommand(SQLModel):
    centre_id: str = Field(min_length=1, max_length=36)
    transition: TemporaryCardTransitionType
    idempotency_key: str = Field(min_length=16, max_length=128)
