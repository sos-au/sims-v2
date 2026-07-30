"""Local password authentication and server-side sessions."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func
from sqlmodel import Session, select

from app.core.time import utc_now_naive
from app.models.user import AuthSession, IdentityAccount, LocalCredential, User
from app.services.auth import maybe_bootstrap_admin

SESSION_COOKIE_NAME = "sims_session"
SESSION_MAX_AGE_SECONDS = 8 * 60 * 60
SESSION_IDLE_SECONDS = 30 * 60
PASSWORD_MIN_LENGTH = 15
PASSWORD_MAX_LENGTH = 128
PASSWORD_VERIFY_MAX_LENGTH = 1024
PASSWORD_ITERATIONS = 600_000
LOCAL_ISSUER = "sims-local"
MAX_LOGIN_ATTEMPTS = 5
LOGIN_WINDOW_SECONDS = 15 * 60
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
_login_attempts: dict[str, list[datetime]] = {}


class AuthError(RuntimeError):
    pass


class RateLimitError(AuthError):
    pass


@dataclass(frozen=True)
class LoginResult:
    user: User
    session: AuthSession
    session_token: str


def canonical_username(value: str) -> str:
    return value.strip().casefold()


def canonical_email(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    return value.strip().casefold()


def get_user_by_username(db: Session, username: str) -> User | None:
    return db.exec(
        select(User).where(func.lower(User.username) == canonical_username(username))
    ).first()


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


def _derive(password: str, salt: bytes, iterations: int) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)


def hash_password(password: str) -> tuple[str, str, int]:
    salt = secrets.token_bytes(16)
    digest = _derive(password, salt, PASSWORD_ITERATIONS)
    return (
        base64.b64encode(digest).decode(),
        base64.b64encode(salt).decode(),
        PASSWORD_ITERATIONS,
    )


def verify_password(password: str, credential: LocalCredential | None) -> bool:
    if len(password) > PASSWORD_VERIFY_MAX_LENGTH:
        hmac.compare_digest(_derive("", _DUMMY_SALT, PASSWORD_ITERATIONS), _DUMMY_HASH)
        return False
    if credential is None:
        hmac.compare_digest(_derive(password, _DUMMY_SALT, PASSWORD_ITERATIONS), _DUMMY_HASH)
        return False
    salt = base64.b64decode(credential.password_salt.encode())
    expected = base64.b64decode(credential.password_hash.encode())
    actual = _derive(password, salt, credential.iterations)
    if credential.iterations < PASSWORD_ITERATIONS:
        _derive(password, _DUMMY_SALT, PASSWORD_ITERATIONS - credential.iterations)
    return hmac.compare_digest(actual, expected)


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return utc_now_naive()


def _check_login_rate_limit(username: str) -> None:
    now = _now()
    window_start = now - timedelta(seconds=LOGIN_WINDOW_SECONDS)
    attempts = [ts for ts in _login_attempts.get(username, []) if ts > window_start]
    if len(attempts) >= MAX_LOGIN_ATTEMPTS:
        _login_attempts[username] = attempts
        raise RateLimitError("too many login attempts")
    attempts.append(now)
    _login_attempts[username] = attempts


def _clear_login_attempts(username: str) -> None:
    _login_attempts.pop(username, None)


def create_local_identity(
    db: Session,
    *,
    username: str,
    password: str,
    email: str | None = None,
    first_name: str | None = None,
    last_name: str | None = None,
    is_active: bool = True,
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
    db.commit()
    db.refresh(user)
    maybe_bootstrap_admin(db, user)
    db.refresh(user)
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


def create_session(db: Session, user: User) -> LoginResult:
    token = secrets.token_urlsafe(32)
    now = _now()
    session = AuthSession(
        user_id=user.id,
        token_digest=token_digest(token),
        csrf_token=secrets.token_urlsafe(32),
        user_security_version=user.security_version,
        last_seen_at=now,
        idle_expires_at=now + timedelta(seconds=SESSION_IDLE_SECONDS),
        expires_at=now + timedelta(seconds=SESSION_MAX_AGE_SECONDS),
    )
    user.last_login_at = now
    db.add(user)
    db.add(session)
    db.commit()
    db.refresh(session)
    return LoginResult(user=user, session=session, session_token=token)


def login(db: Session, *, username: str, password: str) -> LoginResult:
    username = canonical_username(username)
    _check_login_rate_limit(username)
    user = get_user_by_username(db, username)
    credential = None
    if user is not None:
        credential = db.exec(
            select(LocalCredential).where(LocalCredential.user_id == user.id)
        ).first()
    password_ok = verify_password(password, credential)
    if user is None or not user.is_active or not password_ok:
        raise AuthError("invalid credentials")
    _clear_login_attempts(username)
    return create_session(db, user)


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
