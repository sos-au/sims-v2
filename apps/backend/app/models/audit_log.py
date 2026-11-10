"""AuditLog — an append-only record of who changed what, across entities.

Generic by design (``entity_type`` + ``entity_id``) rather than one table per
entity, so new entities can be audited by calling
:func:`app.services.audit_service.record_audit` without a migration. One row
per changed field keeps the history readable (e.g. "status: WAITING -> REMOVED")
instead of a single opaque JSON blob per action.
"""

from datetime import datetime
from typing import Optional

from sqlmodel import Field, SQLModel

from app.core.time import UTCDateTime, utc_now
from app.models.base import AuditBase


class AuditLog(AuditBase, table=True):
    __tablename__ = "audit_log"

    entity_type: str = Field(max_length=40, nullable=False, index=True)
    entity_id: str = Field(max_length=36, nullable=False, index=True)
    action: str = Field(max_length=40, nullable=False)
    event_class: str = Field(default="DOMAIN_CHANGE", max_length=32, nullable=False)
    source: str = Field(default="API", max_length=32, nullable=False)
    schema_version: int = Field(default=1, nullable=False)
    field: Optional[str] = Field(default=None, max_length=60, nullable=True)
    old_value: Optional[str] = Field(default=None, nullable=True)
    new_value: Optional[str] = Field(default=None, nullable=True)
    correlation_id: Optional[str] = Field(default=None, max_length=64, nullable=True, index=True)
    reason: Optional[str] = Field(default=None, max_length=500, nullable=True)
    subject_version: Optional[int] = Field(default=None, nullable=True)
    redaction_policy: str = Field(default="default-v1", max_length=32, nullable=False)
    # Scopes visibility for CENTRE_ADMIN readers; null for entities with no
    # single owning centre (e.g. a national-level user/role change).
    centre_id: Optional[str] = Field(
        default=None, foreign_key="centre.id", max_length=36, nullable=True, index=True
    )


class AuditDenialCoalesce(SQLModel, table=True):
    """Database gate preventing duplicate denial evidence in one time bucket."""

    __tablename__ = "audit_denial_coalesce"

    key: str = Field(primary_key=True, max_length=255)
    recorded_at: datetime = Field(default_factory=utc_now, sa_type=UTCDateTime, nullable=False)


# ---------------------------------------------------------------------------
# API schemas
# ---------------------------------------------------------------------------


class AuditLogRead(SQLModel):
    entity_type: str
    entity_reference: Optional[str] = None
    action: str
    event_class: str
    source: str
    schema_version: int
    field: Optional[str] = None
    old_value: Optional[str] = None
    new_value: Optional[str] = None
    correlation_id: Optional[str] = None
    reason: Optional[str] = None
    subject_version: Optional[int] = None
    redaction_policy: str = "default-v1"
    centre_reference: Optional[str] = None
    actor_name: Optional[str] = None
    created_at: datetime
    # Plain words for the screen and the CSV. The JSON export leaves them out.
    action_label: Optional[str] = None
    entity_label: Optional[str] = None
    class_label: Optional[str] = None
    source_label: Optional[str] = None
    field_label: Optional[str] = None
    old_display: Optional[str] = None
    new_display: Optional[str] = None
    reason_display: Optional[str] = None


PLAIN_LABEL_FIELDS = frozenset(
    {
        "action_label",
        "entity_label",
        "class_label",
        "source_label",
        "field_label",
        "old_display",
        "new_display",
        "reason_display",
    }
)


class AuditFilterOption(SQLModel):
    value: str
    label: str


class AuditFilterOptions(SQLModel):
    entity_types: list[AuditFilterOption]
    event_classes: list[AuditFilterOption]
    actions: list[AuditFilterOption]
    sources: list[AuditFilterOption]


class AuditLogListResponse(SQLModel):
    total: int
    items: list[AuditLogRead]
    snapshot_at: datetime
