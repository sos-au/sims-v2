"""Decision 022 attendance intake and reconciliation state."""

from __future__ import annotations

import json
from datetime import datetime
from enum import Enum
from typing import Annotated, Any, Literal

from pydantic import Field as PydanticField
from pydantic import field_validator
from sqlalchemy import Column, ForeignKeyConstraint, Index, Text, UniqueConstraint, text
from sqlmodel import Field, SQLModel

from app.core.time import UTCDateTime, utc_now
from app.models.base import AuditBase

MAX_IMPORT_ROWS = 10_000
MAX_IMPORT_BYTES = 25 * 1024 * 1024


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
    ALREADY_RECORDED = "ALREADY_RECORDED"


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
        Index(
            "uq_attendance_intake_batch_event",
            "batch_id",
            "logical_event_key",
            unique=True,
            sqlite_where=text("state NOT IN ('SUPERSEDED', 'WITHDRAWN')"),
        ),
        Index("ix_attendance_intake_centre_state", "centre_id", "state"),
        Index("ix_attendance_intake_batch_state", "batch_id", "state"),
        Index("ix_attendance_intake_centre_person", "centre_id", "person_key"),
        Index(
            "uq_attendance_intake_event_active",
            "centre_id",
            "source_issuer",
            "logical_event_key",
            unique=True,
            sqlite_where=text("state NOT IN ('SUPERSEDED', 'WITHDRAWN')"),
        ),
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
    source_issuer: str | None = Field(default=None, max_length=128, nullable=True)
    person_key: str | None = Field(default=None, max_length=64, nullable=True)
    likely_contractor: bool = Field(default=False, nullable=False)
    likely_contractor_source: str | None = Field(default=None, max_length=16, nullable=True)
    corrected_first_name: str | None = Field(default=None, max_length=100, nullable=True)
    corrected_last_name: str | None = Field(default=None, max_length=255, nullable=True)
    corrected_mobile: str | None = Field(default=None, max_length=64, nullable=True)
    corrected_email: str | None = Field(default=None, max_length=255, nullable=True)
    corrected_normalised_name: str | None = Field(default=None, max_length=356, nullable=True)
    corrected_normalised_mobile: str | None = Field(default=None, max_length=32, nullable=True)
    corrected_normalised_email: str | None = Field(default=None, max_length=255, nullable=True)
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
    value_set: str | None = Field(default=None, max_length=16, nullable=True)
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
    action_id: str | None = Field(
        default=None,
        foreign_key="attendance_import_action.id",
        max_length=36,
        nullable=True,
        index=True,
    )


class AttendanceSubjectLink(AuditBase, table=True):
    __tablename__ = "attendance_subject_link"
    __table_args__ = (
        Index(
            "uq_attendance_subject_link_record",
            "intake_record_id",
            unique=True,
            sqlite_where=text("state = 'ACTIVE'"),
        ),
        Index(
            "uq_attendance_subject_link_event",
            "centre_id",
            "source_issuer",
            "logical_event_key",
            unique=True,
            sqlite_where=text("state = 'ACTIVE'"),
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
    created_attendance: bool = Field(default=True, nullable=False)


class AttendanceImportAction(AuditBase, table=True):
    __tablename__ = "attendance_import_action"
    __table_args__ = (Index("ix_attendance_import_action_centre", "centre_id", "created_at"),)

    centre_id: str = Field(foreign_key="centre.id", max_length=36, nullable=False)
    actor_user_id: str = Field(foreign_key="user.id", max_length=36, nullable=False)
    kind: str = Field(max_length=32, nullable=False)
    reason: str | None = Field(default=None, max_length=500, nullable=True)
    target_id: str | None = Field(default=None, max_length=36, nullable=True)
    summary_json: str = Field(sa_column=Column(Text, nullable=False))
    undone_at: datetime | None = Field(default=None, sa_type=UTCDateTime, nullable=True)
    undone_by: str | None = Field(default=None, max_length=36, nullable=True)
    undo_of_action_id: str | None = Field(default=None, max_length=36, nullable=True)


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
    corrected_first_name: str | None = Field(default=None, max_length=100)
    corrected_last_name: str | None = Field(default=None, max_length=255)
    corrected_mobile: str | None = Field(default=None, max_length=64)
    corrected_email: str | None = Field(default=None, max_length=255)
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
    source_revision: str | None = Field(default=None, min_length=1, max_length=128)
    source_system: str = Field(default="attendance-csv", min_length=1, max_length=64)
    source_issuer: str = Field(default="attendance-csv", min_length=1, max_length=128)
    intent: str = Field(default="ATTENDANCE", min_length=1, max_length=64)


class ImportUploadSummary(SQLModel):
    rows_in_file: int = 0
    added: int = 0
    already_in_sims: int = 0
    already_in_queue: int = 0
    duplicates_in_file: int = 0
    unreadable: int = 0


class AttendanceMatchingRunCommand(SQLModel):
    # None re-scores every row of the centre that is still in the queue.
    record_ids: list[Annotated[str, Field(min_length=1, max_length=36)]] | None = Field(
        default=None, max_length=MAX_IMPORT_ROWS
    )


class MatchingRunResult(SQLModel):
    rescored: int
    people_newly_suggested: int


MAX_ACTION_ROWS = 5_000
SkipReason = Literal[
    "changed",
    "wrong_state",
    "attendance_corrected",
    "duplicate_event",
    "not_in_person",
    "target_not_found",
    "not_clear",
]
DeleteReasonCode = Literal["CONTRACTOR", "DELIVERY", "VISITOR", "TEST_OR_JUNK", "OTHER"]
RecordId = Annotated[str, Field(min_length=1, max_length=36)]


class SkippedRow(SQLModel):
    record_id: str
    reason: SkipReason


class ActionResult(SQLModel):
    action_id: str | None = None
    matched: int = 0
    already_recorded: int = 0
    undone: int = 0
    deleted: int = 0
    restored: int = 0
    tagged: int = 0
    skipped: list[SkippedRow] = PydanticField(default_factory=list)


class ImportRowRef(SQLModel):
    record_id: str = Field(min_length=1, max_length=36)
    row_version: int = Field(ge=1)


class AttendanceMatchCommand(SQLModel):
    target_id: str = Field(min_length=1, max_length=36)
    expected_row_version: int = Field(ge=1)


class AttendanceUndoCommand(SQLModel):
    rows: list[ImportRowRef] = Field(min_length=1, max_length=MAX_ACTION_ROWS)
    reason: str = Field(min_length=1, max_length=500)


class AttendanceDeleteCommand(SQLModel):
    rows: list[ImportRowRef] = Field(min_length=1, max_length=MAX_ACTION_ROWS)
    reason_code: DeleteReasonCode
    reason_text: str | None = Field(default=None, max_length=500)


class AttendanceRestoreCommand(SQLModel):
    rows: list[ImportRowRef] = Field(min_length=1, max_length=MAX_ACTION_ROWS)


class AttendanceTagCommand(SQLModel):
    record_ids: list[RecordId] = Field(min_length=1, max_length=MAX_ACTION_ROWS)
    likely_contractor: bool


class MatchedSevadarRead(SQLModel):
    id: str
    display_name: str
    status: str


class AttendanceImportActionRead(SQLModel):
    id: str
    centre_id: str
    actor_user_id: str
    kind: str
    reason: str | None
    target_id: str | None
    # The target sevadar's name, so readers need no sevadar.read to see it.
    target_name: str | None
    created_at: datetime
    undone_at: datetime | None
    undone_by: str | None
    undo_of_action_id: str | None
    row_count: int
    counts: dict[str, int]


class TemporaryCardTransitionCommand(SQLModel):
    centre_id: str = Field(min_length=1, max_length=36)
    transition: TemporaryCardTransitionType
    idempotency_key: str = Field(min_length=16, max_length=128)


# --- review by person and bulk actions --------------------------------------------------------

MAX_PERSON_ROWS = 1_000
MAX_PERSON_CANDIDATES = 10
BULK_ROWS_REFUSAL = (
    "Nothing was changed: more than 5,000 check-ins were selected. "
    "Select 5,000 or fewer and try again."
)


def _bounded_rows(value: list[Any]) -> list[Any]:
    if len(value) > MAX_ACTION_ROWS:
        raise ValueError(BULK_ROWS_REFUSAL)
    return value


class RowRefRead(SQLModel):
    record_id: str = Field(min_length=1, max_length=36)
    row_version: int = Field(ge=1)


class CandidateRead(SQLModel):
    target_id: str
    human_ref: str | None
    display_name: str
    status: str
    mobile: str | None
    email: str | None
    signals: list[str]
    photo_url: str | None
    centre_name: str
    profile_viewable: bool


class EarlierMatchRead(SQLModel):
    target_id: str
    human_ref: str | None
    display_name: str
    mobile: str | None
    email: str | None
    status: str
    count: int
    photo_url: str | None
    centre_name: str
    profile_viewable: bool


class PersonGroupRead(SQLModel):
    person_key: str
    first_name: str | None
    last_name: str | None
    mobile: str | None
    email: str | None
    corrected: dict[str, str]
    visitor_statuses: list[str]
    company_names: list[str]
    row_count: int
    tagged_count: int
    warning_count: int
    first_event_time: datetime | None
    last_event_time: datetime | None
    rows: list[RowRefRead]
    candidates: list[CandidateRead]
    earlier_matches: list[EarlierMatchRead]
    clear: bool
    bulk_acceptable: bool


class PeoplePage(SQLModel):
    items: list[PersonGroupRead]
    total: int
    truncated: bool = False


class MatchedToRead(SQLModel):
    target_id: str
    human_ref: str | None = None
    display_name: str
    count: int


class TopCandidateRead(SQLModel):
    target_id: str
    display_name: str


class PersonSummaryRead(SQLModel):
    person_key: str
    first_name: str | None
    last_name: str | None
    mobile: str | None
    email: str | None
    corrected: dict[str, str]
    row_count: int
    first_event_time: datetime | None
    last_event_time: datetime | None
    review_count: int
    contractor_count: int
    matched: list[MatchedToRead]
    already_count: int
    deleted_count: int
    invalid_count: int
    rows: list[RowRefRead]
    top_candidate: TopCandidateRead | None = None


class SevadarSearchRead(SQLModel):
    items: list[CandidateRead]
    more: bool = False


class PeopleTablePage(SQLModel):
    items: list[PersonSummaryRead]
    total: int
    truncated: bool = False


class ImportSummary(SQLModel):
    centre_name: str = ""
    review_people: int = 0
    review_rows: int = 0
    contractor_people: int = 0
    contractor_rows: int = 0
    matched_rows: int = 0
    already_recorded_rows: int = 0
    deleted_rows: int = 0
    invalid_rows: int = 0
    bulk_people: int = 0
    bulk_rows: int = 0
    truncated: bool = False
    total_rows: int = 0
    batch_count: int = 0
    people: int = 0
    matched_profiles: int = 0


class AcceptClearItem(SQLModel):
    person_key: str = Field(min_length=1, max_length=64)
    target_id: str = Field(min_length=1, max_length=36)
    human_ref: str | None = Field(default=None, max_length=100)
    display_name: str = Field(max_length=500)
    centre_name: str = Field(min_length=1, max_length=100)
    first_name: str | None = Field(default=None, max_length=100)
    last_name: str | None = Field(default=None, max_length=255)
    mobile: str | None = Field(default=None, max_length=64)
    signals: list[str] = PydanticField(default_factory=list, max_length=50)
    rows: list[RowRefRead] = Field(max_length=MAX_PERSON_ROWS)


class PersonMatchCommand(SQLModel):
    person_key: str = Field(min_length=1, max_length=64)
    target_id: str = Field(min_length=1, max_length=36)
    rows: list[RowRefRead] = Field(min_length=1)

    @field_validator("rows")
    @classmethod
    def bound_rows(cls, value: list[RowRefRead]) -> list[RowRefRead]:
        return _bounded_rows(value)


class BulkAssignCommand(SQLModel):
    target_id: str = Field(min_length=1, max_length=36)
    rows: list[RowRefRead] = Field(min_length=1)
    reason: str | None = Field(default=None, max_length=500)

    @field_validator("rows")
    @classmethod
    def bound_rows(cls, value: list[RowRefRead]) -> list[RowRefRead]:
        return _bounded_rows(value)


class BulkDeleteCommand(SQLModel):
    rows: list[RowRefRead] = Field(min_length=1)
    reason_code: DeleteReasonCode
    reason_text: str | None = Field(default=None, max_length=500)

    @field_validator("rows")
    @classmethod
    def bound_rows(cls, value: list[RowRefRead]) -> list[RowRefRead]:
        return _bounded_rows(value)


class BulkTagCommand(SQLModel):
    record_ids: list[RecordId] = Field(min_length=1)
    likely_contractor: bool

    @field_validator("record_ids")
    @classmethod
    def bound_rows(cls, value: list[str]) -> list[str]:
        return _bounded_rows(value)


class AcceptClearApplyCommand(SQLModel):
    items: list[AcceptClearItem] = Field(min_length=1, max_length=MAX_ACTION_ROWS)

    @field_validator("items")
    @classmethod
    def bound_rows(cls, value: list[AcceptClearItem]) -> list[AcceptClearItem]:
        if sum(len(item.rows) for item in value) > MAX_ACTION_ROWS:
            raise ValueError(BULK_ROWS_REFUSAL)
        return value
