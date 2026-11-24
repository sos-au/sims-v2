"""Frozen v1 identity digest for SIMS allocation drafts (also used by migration 0152).

This detects a changed submitter on the same source row. It is not a matching
key: distinct submissions from two people with the same name remain distinct.
"""

import hashlib
import json


def identity_digest_v1(*parts: str | None) -> str:
    normalized = [" ".join((part or "").split()).casefold() for part in parts]
    payload = json.dumps(normalized, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def verified_reference_v1(
    location: str | None, mode: str | None, reference: str | None
) -> str | None:
    """A source-local identifier, never a cross-centre or name-based identity."""
    if (
        location
        and mode == "verified"
        and reference
        and reference.isascii()
        and reference.isdigit()
        and 1 <= len(reference) <= 9
    ):
        return identity_digest_v1(location, str(int(reference)))
    return None
