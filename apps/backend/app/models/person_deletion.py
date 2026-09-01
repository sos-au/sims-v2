"""Non-personal state and API contracts for permanent person deletion."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from sqlalchemy import JSON, Column
from sqlmodel import Field, SQLModel

from app.core.time import UTCDateTime, utc_now
from app.models.base import AuditBase


class DeletionType(str, Enum):
    SANGAT = "SANGAT"
    SEVADAR = "SEVADAR"


class PersonDeletionReason(str, Enum):
    DUPLICATE_RECORD = "DUPLICATE_RECORD"
    DATA_CORRECTION = "DATA_CORRECTION"
    SUBJECT_REQUEST = "SUBJECT_REQUEST"
    DECEASED = "DECEASED"
    MIGRATION_CLEANUP = "MIGRATION_CLEANUP"
    OTHER = "OTHER"


class PersonDeletionReviewAction(str, Enum):
    RESOLVED = "PERSON_DELETE_REVIEW_RESOLVED"
    APPROVED = "PERSON_DELETE_APPROVED"


class DeletionOperationStatus(str, Enum):
    STAGED = "STAGED"
    DB_COMMITTED_PENDING_PURGE = "DB_COMMITTED_PENDING_PURGE"
    COMPLETE = "COMPLETE"
    PURGE_FAILED = "PURGE_FAILED"


class DeletionBlocker(SQLModel):
    model_config = {"extra": "forbid"}

    code: str = Field(min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=500)
    details: list[dict[str, Any]] = Field(default_factory=list)


class DeletionGroup(SQLModel):
    model_config = {"extra": "forbid"}

    key: str = Field(min_length=1, max_length=64)
    count: int = Field(ge=0)
    details: list[dict[str, Any]] = Field(default_factory=list)


class PersonDeletionPreflight(SQLModel):
    model_config = {"extra": "forbid"}

    subject_type: DeletionType
    subject_id: str = Field(min_length=1, max_length=36)
    centre_id: str | None = Field(default=None, max_length=36)
    groups: list[DeletionGroup] = Field(default_factory=list)
    blockers: list[DeletionBlocker] = Field(default_factory=list)
    required_confirmations: list[str] = Field(default_factory=list, max_length=20)
    review_request_id: str | None = Field(default=None, max_length=36)
    review_request_status: str | None = Field(default=None, max_length=32)
    review_request_action: str | None = Field(default=None, max_length=64)
    actor_id: str | None = Field(default=None, max_length=36, exclude=True)
    physical_card_returned: bool | None = Field(default=None, exclude=True)

    @property
    def counts(self) -> dict[str, int]:
        return {group.key: group.count for group in self.groups}


class PersonDeletionRequest(SQLModel):
    model_config = {"extra": "forbid"}

    confirmed: bool = False
    confirmations: list[str] = Field(default_factory=list, max_length=20)
    physical_card_returned: bool | None = None
    reason_code: PersonDeletionReason | None = None


class PersonDeletionResponse(SQLModel):
    model_config = {"extra": "forbid"}

    operation_id: str
    status: DeletionOperationStatus
    preflight: PersonDeletionPreflight


class DeletionOperation(AuditBase, table=True):
    """Deletion workflow state; no person identifiers are retained."""

    __tablename__ = "person_deletion_operation"

    status: DeletionOperationStatus = Field(nullable=False, index=True)
    deletion_type: DeletionType = Field(nullable=False)
    centre_id: str | None = Field(default=None, max_length=36, nullable=True, index=True)
    actor_id: str | None = Field(default=None, max_length=36, nullable=True)
    reason_code: str | None = Field(default=None, max_length=64, nullable=True)
    grouped_counts: dict[str, int] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    staged_keys: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    last_error: str | None = Field(default=None, max_length=500, nullable=True)
    committed_at: datetime | None = Field(default=None, sa_type=UTCDateTime, nullable=True)
    completed_at: datetime | None = Field(default=None, sa_type=UTCDateTime, nullable=True)

    created_at: datetime = Field(default_factory=utc_now, sa_type=UTCDateTime, nullable=False)
    updated_at: datetime = Field(default_factory=utc_now, sa_type=UTCDateTime, nullable=False)
