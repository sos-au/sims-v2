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

from app.models.base import AuditBase


class AuditLog(AuditBase, table=True):
    __tablename__ = "audit_log"

    entity_type: str = Field(max_length=40, nullable=False, index=True)
    entity_id: str = Field(max_length=36, nullable=False, index=True)
    action: str = Field(max_length=40, nullable=False)
    field: Optional[str] = Field(default=None, max_length=60, nullable=True)
    old_value: Optional[str] = Field(default=None, max_length=500, nullable=True)
    new_value: Optional[str] = Field(default=None, max_length=500, nullable=True)
    # Scopes visibility for CENTRE_ADMIN readers; null for entities with no
    # single owning centre (e.g. a national-level user/role change).
    centre_id: Optional[str] = Field(
        default=None, foreign_key="centre.id", max_length=36, nullable=True, index=True
    )


# ---------------------------------------------------------------------------
# API schemas
# ---------------------------------------------------------------------------


class AuditLogRead(SQLModel):
    id: str
    entity_type: str
    entity_id: str
    action: str
    field: Optional[str] = None
    old_value: Optional[str] = None
    new_value: Optional[str] = None
    centre_id: Optional[str] = None
    actor_name: Optional[str] = None
    created_at: datetime


class AuditLogListResponse(SQLModel):
    total: int
    items: list[AuditLogRead]
