"""Plan 16 Package 1 — TOTP MFA factors and recovery codes."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import Field as PydanticField
from sqlmodel import Field, SQLModel

from app.core.time import UTCDateTime
from app.models.base import AuditBase


class MfaFactor(AuditBase, table=True):
    """Enrolled authenticator factor for a user (TOTP for Package 1)."""

    __tablename__ = "mfa_factor"

    user_id: str = Field(foreign_key="user.id", max_length=36, nullable=False, index=True)
    factor_type: str = Field(default="totp", max_length=32, nullable=False)
    # Base32 secret encrypted-at-rest is out of Package 1; store hashed lookup +
    # ciphertext via Fernet later. For local release, secret is stored as base32
    # with DB file protection (Decision 014 local boundary).
    secret: str = Field(max_length=128, nullable=False)
    active_key: Optional[str] = Field(default=None, max_length=36, nullable=True, unique=True)
    label: Optional[str] = Field(default=None, max_length=100)
    confirmed_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
    disabled_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
    last_counter: Optional[int] = Field(default=None, nullable=True)


class MfaRecoveryCode(AuditBase, table=True):
    """One-time recovery codes (hashed). Consumed codes set used_at."""

    __tablename__ = "mfa_recovery_code"

    user_id: str = Field(foreign_key="user.id", max_length=36, nullable=False, index=True)
    code_hash: str = Field(max_length=128, nullable=False)
    used_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)


class MfaEnrolBegin(SQLModel):
    secret: str
    otpauth_uri: str
    factor_id: str


class MfaEnrolBeginRequest(SQLModel):
    """Optional current TOTP when replacing an already-confirmed factor."""

    current_code: str | None = PydanticField(
        default=None, min_length=6, max_length=6, pattern=r"^[0-9]{6}$"
    )


class MfaEnrolConfirm(SQLModel):
    code: str = PydanticField(min_length=6, max_length=6, pattern=r"^[0-9]{6}$")


class MfaEnrolConfirmResponse(SQLModel):
    factor_id: str
    recovery_codes: list[str]


class MfaChallengeRequest(SQLModel):
    code: str = PydanticField(min_length=6, max_length=24, pattern=r"^[0-9A-Fa-f]{6,24}$")


class MfaStatusResponse(SQLModel):
    enrolled: bool
    confirmed: bool
    assurance_level: str
