"""Recoverable feed bearer tokens, authenticated and bound to their exact origin."""

import hmac
import os
import stat
import tempfile
from base64 import urlsafe_b64encode
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from sqlmodel import Session

from app.core.config import settings


class CredentialUnavailable(Exception):
    """A fixed, secret-free diagnostic safe to surface to an administrator."""


def _material(db: Session, *, create: bool) -> bytes:
    shared = settings.EOI_WRAPPING_SECRET.get_secret_value().encode()
    if shared:
        if len(shared) < 32:
            raise CredentialUnavailable(
                "Deployment credential protection is not configured safely."
            )
        return shared
    # The volume that actually holds the database survives desktop upgrades
    # and is common to the web and scheduler processes. Never use a CWD key.
    url = db.get_bind().engine.url
    if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
        raise CredentialUnavailable(
            "A durable deployment secret is required to store the feed key."
        )
    path = Path(url.database).resolve().with_name(".tour-eoi-wrapping-key")
    try:
        if create and not path.exists():
            # Publish an already-complete, mode-0600 file without replacing a
            # concurrently installed key. Never silently rotate an existing key.
            stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
            temp_path = Path(stream.name)
            try:
                with stream:
                    stream.write(os.urandom(32))
                    stream.flush()
                    os.fsync(stream.fileno())
                try:
                    os.link(temp_path, path)
                except FileExistsError:
                    pass
            finally:
                temp_path.unlink(missing_ok=True)
        if path.is_symlink():
            raise CredentialUnavailable("The local feed wrapping key must be a private file.")
        flags = (
            os.O_RDONLY
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_NONBLOCK", 0)
            | getattr(os, "O_BINARY", 0)
        )
        with os.fdopen(os.open(path, flags), "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or (os.name == "posix" and info.st_mode & 0o077):
                raise CredentialUnavailable("The local feed wrapping key must be a private file.")
            material = source.read(33)
    except OSError:
        raise CredentialUnavailable("The local feed wrapping key is unavailable.") from None
    if len(material) != 32:
        raise CredentialUnavailable("The local feed wrapping key is invalid.")
    return material


def _cipher(db: Session, origin: str, *, create: bool) -> Fernet:
    context = b"SIMS/tour-eoi/feed-key/v1\x00" + origin.encode()
    return Fernet(urlsafe_b64encode(hmac.digest(_material(db, create=create), context, "sha256")))


def protect(db: Session, origin: str, key: str) -> str:
    return _cipher(db, origin, create=True).encrypt(key.encode()).decode()


def recover(db: Session, origin: str, ciphertext: str) -> str:
    """Fail closed on key loss or destination mismatch; never use an env key instead."""
    try:
        return _cipher(db, origin, create=False).decrypt(ciphertext).decode()
    except CredentialUnavailable, InvalidToken, UnicodeError:
        return ""
