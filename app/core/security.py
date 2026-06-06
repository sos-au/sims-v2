"""Clerk JWT verification (RS256).

Fetches Clerk's JWKS endpoint, caches the key set for 1 hour, then
verifies every inbound Bearer token.  The ``sub`` claim becomes the
``clerk_user_id`` used to load the User row.
"""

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

    response = httpx.get(settings.CLERK_JWKS_URL, timeout=10)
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
