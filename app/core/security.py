"""Clerk JWT verification (RS256).

Fetches Clerk's JWKS endpoint, caches the key set for 1 hour, then
verifies every inbound Bearer token.  The ``sub`` claim becomes the
``clerk_user_id`` used to load the User row.
"""

import base64
import hashlib
import hmac
import time
from typing import Any

import httpx
from jose import JWTError, jwk, jwt

from app.core.config import settings

# ---------------------------------------------------------------------------
# JWKS cache
# ---------------------------------------------------------------------------

_jwks_cache: dict[str, Any] = {}
_jwks_fetched_at: float = 0.0
_JWKS_TTL_SECONDS = 3600


def _get_jwks() -> dict[str, Any]:
    global _jwks_cache, _jwks_fetched_at

    now = time.monotonic()
    if _jwks_cache and (now - _jwks_fetched_at) < _JWKS_TTL_SECONDS:
        return _jwks_cache

    # Backend API JWKS (api.clerk.com / api.clerk.dev) requires the secret key.
    # Frontend API JWKS (.../.well-known/jwks.json) is public and needs none.
    headers: dict[str, str] = {"Accept": "application/json"}
    if settings.CLERK_SECRET_KEY:
        headers["Authorization"] = f"Bearer {settings.CLERK_SECRET_KEY}"

    response = httpx.get(settings.CLERK_JWKS_URL, headers=headers, timeout=10)
    response.raise_for_status()
    _jwks_cache = response.json()
    _jwks_fetched_at = now
    return _jwks_cache


def _get_signing_key(kid: str) -> Any:
    """Return the RSA public key matching *kid* from Clerk's JWKS."""
    jwks = _get_jwks()
    for key_data in jwks.get("keys", []):
        if key_data.get("kid") == kid:
            return jwk.construct(key_data)

    # Key not found — bust cache and retry once (key rotation)
    global _jwks_fetched_at
    _jwks_fetched_at = 0.0
    jwks = _get_jwks()
    for key_data in jwks.get("keys", []):
        if key_data.get("kid") == kid:
            return jwk.construct(key_data)

    raise ValueError(f"No JWKS key found for kid={kid!r}")


def verify_clerk_token(token: str) -> dict[str, Any]:
    """Verify a Clerk-issued JWT and return its claims.

    Raises:
        JWTError: if the token is invalid, expired, or the signature fails.
        ValueError: if the JWKS key is not found.
    """
    # Peek at header to get kid without full verification
    unverified_header = jwt.get_unverified_header(token)
    kid = unverified_header.get("kid")
    if not kid:
        raise JWTError("JWT header missing 'kid'")

    signing_key = _get_signing_key(kid)

    claims: dict[str, Any] = jwt.decode(
        token,
        signing_key.to_pem().decode(),
        algorithms=["RS256"],
        options={"verify_aud": False},  # Clerk tokens have no audience by default
    )
    return claims


# ---------------------------------------------------------------------------
# Clerk / Svix webhook signature verification
# ---------------------------------------------------------------------------


def verify_clerk_webhook(
    secret: str,
    payload: bytes,
    svix_id: str,
    svix_timestamp: str,
    svix_signature: str,
) -> bool:
    """Verify a Clerk (Svix) webhook signature.

    Svix signs ``"{id}.{timestamp}.{body}"`` with HMAC-SHA256 using the
    base64-decoded portion of the ``whsec_...`` secret, and sends one or more
    space-separated ``v1,<base64sig>`` entries in the ``svix-signature`` header.
    Returns True iff any provided signature matches.
    """
    if not (secret and svix_id and svix_timestamp and svix_signature):
        return False

    key_b64 = secret.split("_", 1)[1] if secret.startswith("whsec_") else secret
    try:
        key = base64.b64decode(key_b64)
    except (ValueError, base64.binascii.Error):
        return False

    signed_content = f"{svix_id}.{svix_timestamp}.".encode() + payload
    expected = base64.b64encode(
        hmac.new(key, signed_content, hashlib.sha256).digest()
    ).decode()

    for part in svix_signature.split():
        _, _, sig = part.partition(",")
        if sig and hmac.compare_digest(expected, sig):
            return True
    return False
