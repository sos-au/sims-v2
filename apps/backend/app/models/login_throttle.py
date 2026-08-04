"""Durable login abuse throttle rows (Plan 16 Package 2)."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlmodel import Field

from app.core.time import UTCDateTime
from app.models.base import AuditBase


class LoginThrottle(AuditBase, table=True):
    """Per username + source fingerprint login attempt / lock state."""

    __tablename__ = "login_throttle"

    throttle_key: str = Field(max_length=320, unique=True, nullable=False, index=True)
    username: str = Field(max_length=255, nullable=False, index=True)
    source_fingerprint: str = Field(default="", max_length=64, nullable=False)
    window_started_at: datetime = Field(sa_type=UTCDateTime, nullable=False)
    attempt_count: int = Field(default=0, nullable=False)
    locked_until: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
