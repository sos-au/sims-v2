"""AuditBase — shared columns for every table."""

import uuid
from datetime import datetime
from typing import Optional

from sqlmodel import Field, SQLModel


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.utcnow()


class AuditBase(SQLModel):
    """Mixin providing UUID PK and audit timestamps.

    All concrete tables inherit from this class *and* set
    ``table=True`` in their own ``class Config`` (or via SQLModel's
    ``model_config``).  The ``id`` field is intentionally defined here
    so every table gets a consistent primary key.
    """

    id: str = Field(
        default_factory=_uuid,
        primary_key=True,
        max_length=36,
        schema_extra={"example": "550e8400-e29b-41d4-a716-446655440000"},
    )
    created_by: Optional[str] = Field(default=None, max_length=36, index=True)
    created_at: datetime = Field(default_factory=_now, nullable=False)
    updated_by: Optional[str] = Field(default=None, max_length=36)
    updated_at: datetime = Field(default_factory=_now, nullable=False)
