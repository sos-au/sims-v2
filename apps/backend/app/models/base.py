"""AuditBase — shared columns for every table."""

import uuid
from datetime import datetime
from typing import Optional

from sqlmodel import Field, SQLModel

from app.core.time import UTCDateTime, utc_now


def new_uuid() -> str:
    return str(uuid.uuid7())


def _now() -> datetime:
    return utc_now()


class AuditBase(SQLModel):
    """Mixin providing UUID PK and audit timestamps.

    All concrete tables inherit from this class *and* set
    ``table=True`` in their own ``class Config`` (or via SQLModel's
    ``model_config``).  The ``id`` field is intentionally defined here
    so every table gets a consistent primary key.
    """

    id: str = Field(
        default_factory=new_uuid,
        primary_key=True,
        max_length=36,
        schema_extra={"example": "0198d9f7-6f3d-7c30-b4d3-8f6c3b8f5a21"},
    )
    created_by: Optional[str] = Field(default=None, max_length=36, index=True)
    created_at: datetime = Field(default_factory=_now, sa_type=UTCDateTime, nullable=False)
    updated_by: Optional[str] = Field(default=None, max_length=36)
    updated_at: datetime = Field(default_factory=_now, sa_type=UTCDateTime, nullable=False)
