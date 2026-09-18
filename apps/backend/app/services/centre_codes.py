"""Canonical centre code allocation."""

import re

from sqlmodel import Session, select

from app.models.centre import Centre

APPROVED_CENTRE_CODES = {
    "Sydney": "SYD",
    "Melbourne": "MEL",
    "Melbourne Property": "MELP",
    "Perth": "PER",
    "Adelaide": "ADL",
    "Brisbane": "BNE",
    "Darwin": "DRW",
    "Hobart": "HBA",
    "Launceston": "LST",
    "Berry": "BER",
    "Coffs Harbour": "COF",
    "Griffith": "GRI",
    "Newcastle": "NEW",
    "Canberra": "CAN",
}


SATELLITE_PARENT_NAMES: dict[str, str] = {
    "Launceston": "Melbourne",
    "Hobart": "Melbourne",
}


def allocate_centre_code(name: str, used: set[str]) -> str:
    """Return a unique centre code up to 10 characters."""
    preferred = APPROVED_CENTRE_CODES.get(name)
    candidates: list[str] = []
    if preferred:
        candidates.append(preferred)
    initials = "".join(
        part[0] for part in name.split() if part and re.fullmatch(r"[A-Za-z0-9]", part[0])
    ).upper()
    if initials:
        candidates.append(initials[:10])
    compact = re.sub(r"[^A-Za-z0-9]", "", name).upper()
    if compact:
        candidates.append(compact[:3])
        candidates.append(compact[:10])
    for candidate in candidates:
        if candidate and candidate not in used:
            used.add(candidate)
            return candidate
    base = (preferred or compact[:3] or "CTR")[:7]
    for suffix in range(2, 100):
        candidate = f"{base}{suffix}"[:10]
        if candidate not in used:
            used.add(candidate)
            return candidate
    raise RuntimeError(f"unable to allocate unique centre code for {name!r}")


def generate_centre_code(db: Session, name: str) -> str:
    """Return the next available canonical code for a centre name."""
    used = set(db.exec(select(Centre.code)).all())
    return allocate_centre_code(name, used)
