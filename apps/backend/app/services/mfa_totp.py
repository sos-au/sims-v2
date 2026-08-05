"""TOTP enrolment, challenge, recovery and replay protection (Plan 16 Package 1).

Uses RFC 6238 TOTP with SHA-1 / 30s / 6 digits — compatible with standard
authenticator apps. No third-party TOTP library required for the local profile.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from dataclasses import dataclass
from datetime import timedelta
from urllib.parse import quote

from sqlalchemy import case, or_, update
from sqlmodel import Session, select

from app.core.config import settings
from app.core.time import utc_now
from app.models.mfa import MfaFactor, MfaRecoveryCode
from app.models.user import AuthSession, User
from app.services import audit_service

ASSURANCE_PASSWORD = "password"
ASSURANCE_TOTP = "totp"
TOTP_STEP_SECONDS = 30
TOTP_DIGITS = 6
TOTP_WINDOW = 1  # accept ±1 step
ASSURANCE_TTL_SECONDS = 10 * 60
MFA_MAX_ATTEMPTS = 5
MFA_LOCK_SECONDS = 15 * 60
ISSUER = "SIMS"


class MfaError(Exception):
    """MFA domain failure (invalid code, replay, not enrolled, …)."""


@dataclass(frozen=True)
class EnrolBeginResult:
    factor: MfaFactor
    secret: str
    otpauth_uri: str


@dataclass(frozen=True)
class EnrolConfirmResult:
    factor: MfaFactor
    recovery_codes: list[str]


def _totp_counter(for_time: float | None = None) -> int:
    return int((time.time() if for_time is None else for_time) // TOTP_STEP_SECONDS)


def totp_code(secret_b32: str, *, for_time: float | None = None, counter: int | None = None) -> str:
    """Return the 6-digit TOTP for ``secret_b32`` at the given time/counter."""
    pad = "=" * ((8 - len(secret_b32) % 8) % 8)
    raw = base64.b32decode(secret_b32.upper() + pad, casefold=True)
    c = _totp_counter(for_time) if counter is None else counter
    msg = struct.pack(">Q", c)
    digest = hmac.new(raw, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    truncated = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(truncated % (10**TOTP_DIGITS)).zfill(TOTP_DIGITS)


def _hash_recovery_code(code: str) -> str:
    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        code.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def generate_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def otpauth_uri(*, username: str, secret: str) -> str:
    label = quote(f"{ISSUER}:{username}")
    return (
        f"otpauth://totp/{label}?secret={secret}&issuer={quote(ISSUER)}"
        f"&algorithm=SHA1&digits={TOTP_DIGITS}&period={TOTP_STEP_SECONDS}"
    )


def active_confirmed_factor(db: Session, user_id: str) -> MfaFactor | None:
    return db.exec(
        select(MfaFactor).where(
            MfaFactor.user_id == user_id,
            MfaFactor.factor_type == "totp",
            MfaFactor.confirmed_at.is_not(None),
            MfaFactor.disabled_at.is_(None),
            MfaFactor.active_key.is_not(None),
        )
    ).first()


def begin_enrol(
    db: Session,
    user: User,
    *,
    session: AuthSession | None = None,
    current_code: str | None = None,
) -> EnrolBeginResult:
    """Start TOTP enrolment. Pending factors are replaced.

    Replacing an already-confirmed factor requires TOTP session assurance and a
    fresh current code (factor-change reauthentication).
    """
    if active_confirmed_factor(db, user.id) is not None:
        if session is None or current_code is None:
            raise MfaError("requires current factor code")
        require_current_totp_for_factor_change(db, session, user, code=current_code)

    existing_pending = db.exec(
        select(MfaFactor).where(
            MfaFactor.user_id == user.id,
            MfaFactor.confirmed_at.is_(None),
            MfaFactor.disabled_at.is_(None),
        )
    ).all()
    for row in existing_pending:
        row.disabled_at = utc_now()
        db.add(row)

    secret = generate_secret()
    factor = MfaFactor(
        user_id=user.id,
        factor_type="totp",
        secret=secret,
        label="Authenticator",
        created_by=user.id,
        updated_by=user.id,
    )
    db.add(factor)
    db.commit()
    db.refresh(factor)
    return EnrolBeginResult(
        factor=factor,
        secret=secret,
        otpauth_uri=otpauth_uri(username=user.username, secret=secret),
    )


def _verify_totp_against_factor(factor: MfaFactor, code: str) -> int:
    """Return matching counter or raise MfaError. Enforces replay via last_counter."""
    code = (code or "").strip()
    if not code.isdigit() or len(code) != TOTP_DIGITS:
        raise MfaError("invalid code")
    current = _totp_counter()
    for offset in range(-TOTP_WINDOW, TOTP_WINDOW + 1):
        counter = current + offset
        if factor.last_counter is not None and counter <= factor.last_counter:
            continue
        if hmac.compare_digest(totp_code(factor.secret, counter=counter), code):
            return counter
    # Explicit replay of the last accepted counter
    if factor.last_counter is not None:
        if hmac.compare_digest(totp_code(factor.secret, counter=factor.last_counter), code):
            raise MfaError("replay")
    raise MfaError("invalid code")


def confirm_enrol(db: Session, user: User, *, code: str) -> EnrolConfirmResult:
    factor = db.exec(
        select(MfaFactor).where(
            MfaFactor.user_id == user.id,
            MfaFactor.confirmed_at.is_(None),
            MfaFactor.disabled_at.is_(None),
        )
    ).first()
    if factor is None:
        raise MfaError("no pending enrolment")
    counter = _verify_totp_against_factor(factor, code)
    # Disable any previously confirmed factors (single active TOTP).
    for old in db.exec(
        select(MfaFactor).where(
            MfaFactor.user_id == user.id,
            MfaFactor.confirmed_at.is_not(None),
            MfaFactor.disabled_at.is_(None),
            MfaFactor.id != factor.id,
        )
    ).all():
        old.disabled_at = utc_now()
        old.active_key = None
        db.add(old)

    now = utc_now()
    db.flush()
    confirmed = db.execute(
        update(MfaFactor)
        .where(
            MfaFactor.id == factor.id,
            MfaFactor.confirmed_at.is_(None),
            MfaFactor.disabled_at.is_(None),
        )
        .values(
            confirmed_at=now,
            last_counter=counter,
            active_key=user.id,
            updated_by=user.id,
            updated_at=now,
        )
    )
    if confirmed.rowcount != 1:
        db.rollback()
        raise MfaError("enrolment changed")
    db.refresh(factor)

    # Rotate recovery codes
    for old_code in db.exec(
        select(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user.id)
    ).all():
        db.delete(old_code)

    plain_codes: list[str] = []
    for _ in range(8):
        plain = secrets.token_hex(12)
        plain_codes.append(plain)
        db.add(
            MfaRecoveryCode(
                user_id=user.id,
                code_hash=_hash_recovery_code(plain),
                created_by=user.id,
                updated_by=user.id,
            )
        )

    audit_service.record_registered(
        db,
        action="mfa.enrol",
        entity_type="mfa_factor",
        entity_id=factor.id,
        actor_id=user.id,
        field="totp",
        old_value=None,
        new_value="confirmed",
    )
    db.commit()
    db.refresh(factor)
    return EnrolConfirmResult(factor=factor, recovery_codes=plain_codes)


def _record_failed_challenge(db: Session, user: User) -> None:
    now = utc_now()
    lock_expired = User.mfa_locked_until.is_not(None) & (User.mfa_locked_until <= now)
    next_attempt_count = case(
        (lock_expired, 1),
        else_=User.mfa_attempt_count + 1,
    )
    next_locked_until = case(
        (lock_expired, None),
        (
            User.mfa_locked_until.is_(None) & (User.mfa_attempt_count + 1 >= MFA_MAX_ATTEMPTS),
            now + timedelta(seconds=MFA_LOCK_SECONDS),
        ),
        else_=User.mfa_locked_until,
    )
    db.execute(
        update(User)
        .where(User.id == user.id)
        .values(
            mfa_attempt_count=next_attempt_count,
            mfa_locked_until=next_locked_until,
            updated_at=now,
        )
    )
    db.commit()
    db.refresh(user)


def elevate_session(db: Session, session: AuthSession, user: User, *, code: str) -> AuthSession:
    """Verify TOTP or recovery code and raise session assurance to totp."""
    now = utc_now()
    previous_assurance = ASSURANCE_TOTP if has_totp_assurance(session) else ASSURANCE_PASSWORD
    if user.mfa_locked_until is not None and user.mfa_locked_until > now:
        raise MfaError("too many attempts")
    factor = active_confirmed_factor(db, user.id)
    if factor is None:
        raise MfaError("not enrolled")

    try:
        counter = _verify_totp_against_factor(factor, code)
        updated = db.execute(
            update(MfaFactor)
            .where(
                MfaFactor.id == factor.id,
                MfaFactor.disabled_at.is_(None),
                MfaFactor.confirmed_at.is_not(None),
                or_(MfaFactor.last_counter.is_(None), MfaFactor.last_counter < counter),
            )
            .values(last_counter=counter, updated_by=user.id, updated_at=utc_now())
        )
        if updated.rowcount != 1:
            raise MfaError("replay")
    except MfaError as totp_exc:
        if str(totp_exc) == "replay":
            raise
        # Try recovery code
        code_norm = (code or "").strip().lower()
        matched = None
        matched_hash = _hash_recovery_code(code_norm)
        for row in db.exec(
            select(MfaRecoveryCode).where(
                MfaRecoveryCode.user_id == user.id,
                MfaRecoveryCode.used_at.is_(None),
            )
        ).all():
            if hmac.compare_digest(row.code_hash, matched_hash):
                matched = row
                break
        if matched is None:
            _record_failed_challenge(db, user)
            raise MfaError("invalid code") from totp_exc
        consumed = db.execute(
            update(MfaRecoveryCode)
            .where(MfaRecoveryCode.id == matched.id, MfaRecoveryCode.used_at.is_(None))
            .values(
                code_hash=matched_hash,
                used_at=utc_now(),
                updated_by=user.id,
                updated_at=utc_now(),
            )
        )
        if consumed.rowcount != 1:
            raise MfaError("replay")

    session.assurance_level = ASSURANCE_TOTP
    session.assurance_expires_at = now + timedelta(seconds=ASSURANCE_TTL_SECONDS)
    user.mfa_attempt_count = 0
    user.mfa_locked_until = None
    db.add(session)
    db.add(user)
    audit_service.record_registered(
        db,
        action="mfa.step_up",
        entity_type="auth_session",
        entity_id=session.id,
        actor_id=user.id,
        field="assurance_level",
        old_value=previous_assurance,
        new_value=ASSURANCE_TOTP,
    )
    db.commit()
    db.refresh(session)
    return session


def require_current_totp_for_factor_change(
    db: Session, session: AuthSession, user: User, *, code: str
) -> None:
    """Factor change requires a fresh TOTP under current high assurance."""
    now = utc_now()
    if user.mfa_locked_until is not None and user.mfa_locked_until > now:
        raise MfaError("too many attempts")
    if not has_totp_assurance(session):
        raise MfaError("requires totp assurance")
    factor = active_confirmed_factor(db, user.id)
    if factor is None:
        raise MfaError("not enrolled")
    try:
        counter = _verify_totp_against_factor(factor, code)
        updated = db.execute(
            update(MfaFactor)
            .where(
                MfaFactor.id == factor.id,
                MfaFactor.disabled_at.is_(None),
                MfaFactor.confirmed_at.is_not(None),
                or_(MfaFactor.last_counter.is_(None), MfaFactor.last_counter < counter),
            )
            .values(last_counter=counter, updated_by=user.id, updated_at=utc_now())
        )
        if updated.rowcount != 1:
            raise MfaError("replay")
    except MfaError:
        db.rollback()
        _record_failed_challenge(db, user)
        raise
    user.mfa_attempt_count = 0
    user.mfa_locked_until = None
    db.add(user)
    db.commit()


def has_totp_assurance(session: AuthSession) -> bool:
    return (
        session.assurance_level == ASSURANCE_TOTP
        and session.assurance_expires_at is not None
        and session.assurance_expires_at > utc_now()
    )
