"""Local password authentication and server-side sessions."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import case, func, update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.core.config import settings
from app.core.time import utc_now
from app.models.login_throttle import LoginThrottle
from app.models.user import AuthSession, IdentityAccount, LocalCredential, User
from app.services import audit_service
from app.services.auth import maybe_bootstrap_admin

SESSION_COOKIE_NAME = "sims_session"
SESSION_MAX_AGE_SECONDS = 8 * 60 * 60
SESSION_IDLE_SECONDS = 8 * 60 * 60
PASSWORD_MIN_LENGTH = 15
PASSWORD_MAX_LENGTH = 128
PASSWORD_VERIFY_MAX_LENGTH = 1024
PASSWORD_ITERATIONS = 600_000
PASSWORD_MAX_ITERATIONS = 1_000_000
LOCAL_ISSUER = "sims-local"
MAX_LOGIN_ATTEMPTS = 5
LOGIN_WINDOW_SECONDS = 15 * 60
LOGIN_THROTTLE_MAX_ROWS = 10_000
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

_BLOCKED_PASSWORDS = {
    "admin",
    "administrator",
    "changeme",
    "demo",
    "letmein",
    "password",
    "password123",
    "passwordpassword",
    "qwerty",
    "rssb",
    "satsang",
    "seva",
    "sims",
    "welcome",
}

_DUMMY_SALT = b"sims-local-auth-dummy-salt"
_DUMMY_HASH = hashlib.pbkdf2_hmac("sha256", b"invalid-password", _DUMMY_SALT, PASSWORD_ITERATIONS)


class AuthError(RuntimeError):
    pass


class RateLimitError(AuthError):
    pass


class AmbiguousUsernameError(AuthError, ValueError):
    pass


@dataclass(frozen=True)
class LoginResult:
    user: User
    session: AuthSession
    session_token: str
    password_change_required: bool = False


def _strict_b64(value: str) -> bytes:
    try:
        if not value or len(value) % 4:
            raise ValueError
        decoded = base64.b64decode(value.encode("ascii"), validate=True)
    except (ValueError, UnicodeEncodeError, binascii.Error) as error:
        raise ValueError("invalid credential encoding") from error
    if base64.b64encode(decoded).decode("ascii") != value:
        raise ValueError("noncanonical credential encoding")
    return decoded


def canonical_username(value: str) -> str:
    return value.strip().casefold()


def canonical_email(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    return value.strip().casefold()


def get_user_by_username(db: Session, username: str) -> User | None:
    users = db.exec(
        select(User).where(func.lower(User.username) == canonical_username(username))
    ).all()
    if len(users) > 1:
        raise AmbiguousUsernameError("ambiguous username")
    return users[0] if users else None


def validate_username(username: str) -> None:
    if len(username) < 3:
        raise ValueError("username must be at least 3 characters")
    if len(username) > 255:
        raise ValueError("username must be at most 255 characters")


def validate_password_policy(password: str, *, username: str = "") -> None:
    if len(password) < PASSWORD_MIN_LENGTH:
        raise ValueError(f"password must be at least {PASSWORD_MIN_LENGTH} characters")
    if len(password) > PASSWORD_MAX_LENGTH:
        raise ValueError(f"password must be at most {PASSWORD_MAX_LENGTH} characters")
    if not password.strip():
        raise ValueError("password must contain a non-space character")
    normalised_password = password.casefold()
    compact_password = "".join(char for char in normalised_password if char.isalnum())
    if normalised_password in _BLOCKED_PASSWORDS or compact_password in _BLOCKED_PASSWORDS:
        raise ValueError("password is too easy to guess")
    username = canonical_username(username)
    compact_username = "".join(char for char in username if char.isalnum())
    if username and (
        username in normalised_password
        or (compact_username and compact_username in compact_password)
    ):
        raise ValueError("password must not contain the username")


def hash_password(password: str) -> tuple[str, str, int]:
    salt = secrets.token_bytes(32)
    digest = _derive(password, salt, PASSWORD_ITERATIONS)
    return (
        base64.b64encode(digest).decode("ascii"),
        base64.b64encode(salt).decode("ascii"),
        PASSWORD_ITERATIONS,
    )


def _derive(password: str, salt: bytes, iterations: int) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)


def verify_password(password: str, credential: LocalCredential | None) -> bool:
    if len(password) > PASSWORD_VERIFY_MAX_LENGTH:
        hmac.compare_digest(_derive("", _DUMMY_SALT, PASSWORD_ITERATIONS), _DUMMY_HASH)
        return False
    if credential is None:
        hmac.compare_digest(_derive(password, _DUMMY_SALT, PASSWORD_ITERATIONS), _DUMMY_HASH)
        return False
    try:
        salt = _strict_b64(credential.password_salt)
        expected = _strict_b64(credential.password_hash)
        if not salt or len(salt) > 48 or len(expected) != hashlib.sha256().digest_size:
            raise ValueError("invalid credential encoding")
        iterations = int(credential.iterations)
        if iterations < 1 or iterations > PASSWORD_MAX_ITERATIONS:
            raise ValueError("invalid credential iterations")
        actual = _derive(password, salt, iterations)
    except TypeError, ValueError:
        hmac.compare_digest(_derive(password, _DUMMY_SALT, PASSWORD_ITERATIONS), _DUMMY_HASH)
        return False
    matched = hmac.compare_digest(actual, expected)
    if not matched and iterations < PASSWORD_ITERATIONS:
        _derive(password, _DUMMY_SALT, PASSWORD_ITERATIONS)
    return matched


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return utc_now()


def source_fingerprint_from_request(request: object) -> str:
    """Best-effort client fingerprint for throttle bucketing.

    Prefers the first ``X-Forwarded-For`` hop when present (LAN reverse proxy),
    else the ASGI client host. Empty string is a valid shared bucket.
    """
    client = getattr(request, "client", None)
    client_host = getattr(client, "host", None) if client is not None else None
    headers = getattr(request, "headers", None)
    if headers is not None and client_host in settings.trusted_proxy_ips:
        forwarded = headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()[:64]
    return (client_host or "")[:64]


def _throttle_key(username: str, source_fingerprint: str) -> str:
    return f"{username}|{source_fingerprint}"


def prune_login_throttle(db: Session, *, now: datetime | None = None) -> int:
    """Drop expired unlocked rows and cap table size. Returns deleted count."""
    current = now or _now()
    stale_before = current - timedelta(seconds=LOGIN_WINDOW_SECONDS)
    rows = db.exec(select(LoginThrottle)).all()
    deleted = 0
    for row in rows:
        locked = row.locked_until is not None and row.locked_until > current
        if not locked and row.window_started_at < stale_before:
            db.delete(row)
            deleted += 1
    db.flush()
    remaining = list(db.exec(select(LoginThrottle)).all())
    overflow = len(remaining) - LOGIN_THROTTLE_MAX_ROWS
    if overflow > 0:
        unlocked = sorted(
            (row for row in remaining if row.locked_until is None or row.locked_until <= current),
            key=lambda row: row.window_started_at,
        )
        for row in unlocked[:overflow]:
            db.delete(row)
            deleted += 1
        db.flush()
    return deleted


def _check_login_rate_limit(db: Session, username: str, *, source_fingerprint: str = "") -> None:
    """Record one attempt; raise RateLimitError when the bucket is locked."""
    now = _now()
    prune_login_throttle(db, now=now)
    key = _throttle_key(username, source_fingerprint)
    row = db.exec(select(LoginThrottle).where(LoginThrottle.throttle_key == key)).first()
    if row is None:
        retained = db.exec(select(func.count()).select_from(LoginThrottle)).one()
        if retained >= LOGIN_THROTTLE_MAX_ROWS:
            candidates = sorted(
                (
                    item
                    for item in db.exec(select(LoginThrottle)).all()
                    if item.locked_until is None or item.locked_until <= now
                ),
                key=lambda item: item.locked_until or item.window_started_at,
            )
            victim = next((item for item in candidates if item.throttle_key != key), None)
            if victim is None:
                raise RateLimitError("too many login attempts")
            db.delete(victim)
            db.flush()
        row = LoginThrottle(
            throttle_key=key,
            username=username,
            source_fingerprint=source_fingerprint,
            window_started_at=now,
            attempt_count=0,
        )
        db.add(row)
        try:
            db.flush()
        except IntegrityError as exc:
            db.rollback()
            row = db.exec(select(LoginThrottle).where(LoginThrottle.throttle_key == key)).first()
            if row is None:
                raise RateLimitError("too many login attempts") from exc

    if row.locked_until is not None and row.locked_until > now:
        db.commit()
        raise RateLimitError("too many login attempts")

    if row.locked_until is not None and row.locked_until <= now:
        row.locked_until = None
        row.attempt_count = 0
        row.window_started_at = now

    window_end = row.window_started_at + timedelta(seconds=LOGIN_WINDOW_SECONDS)
    if now > window_end:
        row.window_started_at = now
        row.attempt_count = 0

    db.add(row)
    db.flush()

    if row.attempt_count >= MAX_LOGIN_ATTEMPTS:
        row.locked_until = now + timedelta(seconds=LOGIN_WINDOW_SECONDS)
        db.add(row)
        db.commit()
        raise RateLimitError("too many login attempts")

    updated = db.execute(
        update(LoginThrottle)
        .where(
            LoginThrottle.id == row.id,
            LoginThrottle.locked_until.is_(None),
            LoginThrottle.attempt_count < MAX_LOGIN_ATTEMPTS,
        )
        .values(
            attempt_count=LoginThrottle.attempt_count + 1,
            locked_until=case(
                (
                    LoginThrottle.attempt_count + 1 >= MAX_LOGIN_ATTEMPTS,
                    now + timedelta(seconds=LOGIN_WINDOW_SECONDS),
                ),
                else_=None,
            ),
        )
    )
    if updated.rowcount != 1:
        db.commit()
        current = db.exec(select(LoginThrottle).where(LoginThrottle.throttle_key == key)).first()
        if current is None:
            return
        raise RateLimitError("too many login attempts")
    db.commit()


def _clear_login_attempts(db: Session, username: str, *, source_fingerprint: str = "") -> None:
    key = _throttle_key(username, source_fingerprint)
    row = db.exec(select(LoginThrottle).where(LoginThrottle.throttle_key == key)).first()
    if row is not None:
        db.delete(row)
        db.commit()


def create_local_identity(
    db: Session,
    *,
    username: str,
    password: str,
    email: str | None = None,
    first_name: str | None = None,
    last_name: str | None = None,
    is_active: bool = True,
    audit_actor_id: str | None = None,
    allow_bootstrap: bool = False,
    commit: bool = True,
) -> User:
    username = canonical_username(username)
    email = canonical_email(email)
    validate_username(username)
    validate_password_policy(password, username=username)
    if get_user_by_username(db, username) is not None:
        raise ValueError("username already exists")
    if email is not None:
        existing_email = db.exec(select(User).where(func.lower(User.email) == email)).first()
        if existing_email is not None:
            raise ValueError("email already exists")

    user = User(
        username=username,
        email=email,
        first_name=first_name,
        last_name=last_name,
        is_active=is_active,
    )
    db.add(user)
    db.flush()

    db.add(
        IdentityAccount(
            user_id=user.id,
            provider="local",
            issuer=LOCAL_ISSUER,
            subject=username,
            email=email,
            verified_at=_now(),
        )
    )
    password_hash, password_salt, iterations = hash_password(password)
    db.add(
        LocalCredential(
            user_id=user.id,
            password_hash=password_hash,
            password_salt=password_salt,
            iterations=iterations,
        )
    )
    if commit:
        if allow_bootstrap:
            maybe_bootstrap_admin(db, user, actor_id=audit_actor_id, commit=False)
        db.commit()
        db.refresh(user)
    else:
        if allow_bootstrap:
            maybe_bootstrap_admin(db, user, actor_id=audit_actor_id, commit=False)
        db.flush()
    return user


def ensure_local_credential(db: Session, user: User, password: str) -> None:
    validate_password_policy(password, username=user.username)
    existing = db.exec(select(LocalCredential).where(LocalCredential.user_id == user.id)).first()
    password_hash, password_salt, iterations = hash_password(password)
    if existing is None:
        existing = LocalCredential(user_id=user.id)
    existing.password_hash = password_hash
    existing.password_salt = password_salt
    existing.iterations = iterations
    existing.password_changed_at = _now()
    db.add(existing)

    identity = db.exec(
        select(IdentityAccount).where(
            IdentityAccount.provider == "local",
            IdentityAccount.issuer == LOCAL_ISSUER,
            IdentityAccount.subject == canonical_username(user.username),
        )
    ).first()
    if identity is None:
        db.add(
            IdentityAccount(
                user_id=user.id,
                provider="local",
                issuer=LOCAL_ISSUER,
                subject=canonical_username(user.username),
                email=canonical_email(user.email),
                verified_at=_now(),
            )
        )


def create_session(db: Session, user: User, *, restricted: bool = False) -> LoginResult:
    token = secrets.token_urlsafe(32)
    now = _now()
    session = AuthSession(
        assurance_level="password",
        user_id=user.id,
        token_digest=token_digest(token),
        csrf_token=secrets.token_urlsafe(32),
        restricted=restricted,
        user_security_version=user.security_version,
        last_seen_at=now,
        idle_expires_at=now + timedelta(seconds=SESSION_IDLE_SECONDS),
        expires_at=now + timedelta(seconds=SESSION_MAX_AGE_SECONDS),
    )
    user.last_login_at = now
    db.add(user)
    db.add(session)
    audit_service.record_registered(
        db,
        action="auth.login",
        entity_type="user",
        entity_id=user.id,
        actor_id=user.id,
        field="session",
        old_value=None,
        new_value="created",
    )
    db.commit()
    db.refresh(session)
    return LoginResult(
        user=user,
        session=session,
        session_token=token,
        password_change_required=restricted,
    )


def rehash_verified_password(
    db: Session,
    user: User,
    credential: LocalCredential,
    password: str,
) -> None:
    salt = secrets.token_bytes(32)
    digest = _derive(password, salt, PASSWORD_ITERATIONS)
    credential.password_salt = base64.b64encode(salt).decode("ascii")
    credential.password_hash = base64.b64encode(digest).decode("ascii")
    credential.iterations = PASSWORD_ITERATIONS
    credential.password_changed_at = _now()
    db.add(credential)
    audit_service.record_registered(
        db,
        action="auth.password.rehash",
        entity_type="user",
        entity_id=user.id,
        actor_id=user.id,
        field="password_hash",
        old_value="legacy",
        new_value="current",
    )


def login(
    db: Session,
    *,
    username: str,
    password: str,
    source_fingerprint: str = "",
) -> LoginResult:
    username = canonical_username(username)
    source_fingerprint = (source_fingerprint or "")[:64]
    _check_login_rate_limit(db, username, source_fingerprint=source_fingerprint)
    user = get_user_by_username(db, username)
    credential = None
    if user is not None:
        credential = db.exec(
            select(LocalCredential).where(LocalCredential.user_id == user.id)
        ).first()
    password_ok = verify_password(password, credential)
    if (
        user is not None
        and credential is not None
        and password_ok
        and not user.is_active
        and credential.iterations != PASSWORD_ITERATIONS
    ):
        _derive(password, _DUMMY_SALT, PASSWORD_ITERATIONS)
    if user is None or not user.is_active or not password_ok:
        raise AuthError("invalid credentials")
    _clear_login_attempts(db, username, source_fingerprint=source_fingerprint)
    if credential is not None and credential.iterations != PASSWORD_ITERATIONS:
        rehash_verified_password(db, user, credential, password)
    return create_session(db, user, restricted=bool(credential and credential.force_change))


def authenticate_session(db: Session, token: str | None) -> tuple[User, AuthSession]:
    if not token:
        raise AuthError("missing session")
    session = db.exec(
        select(AuthSession).where(AuthSession.token_digest == token_digest(token))
    ).first()
    now = _now()
    if session is None or session.revoked_at is not None:
        raise AuthError("invalid session")
    if session.expires_at <= now or session.idle_expires_at <= now:
        raise AuthError("expired session")
    user = db.get(User, session.user_id)
    if user is None or not user.is_active:
        raise AuthError("invalid user")
    if session.user_security_version != user.security_version:
        raise AuthError("stale session")
    if session.last_seen_at <= now - timedelta(minutes=5):
        session.last_seen_at = now
        session.idle_expires_at = now + timedelta(seconds=SESSION_IDLE_SECONDS)
        db.add(session)
        db.commit()
        db.refresh(session)
    return user, session


def revoke_session(db: Session, token: str | None) -> None:
    if not token:
        return
    session = db.exec(
        select(AuthSession).where(AuthSession.token_digest == token_digest(token))
    ).first()
    if session is not None and session.revoked_at is None:
        session.revoked_at = _now()
        db.add(session)
        db.commit()


def revoke_all_user_sessions(db: Session, user: User) -> None:
    now = _now()
    rows = db.exec(
        select(AuthSession).where(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None))
    ).all()
    for session in rows:
        session.revoked_at = now
        db.add(session)
    user.security_version += 1
    db.add(user)
    db.commit()


def validate_csrf(csrf_header: str | None, session: AuthSession) -> None:
    if not csrf_header or not hmac.compare_digest(csrf_header, session.csrf_token):
        raise AuthError("invalid csrf token")
