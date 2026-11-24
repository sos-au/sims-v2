"""Text, phone and person key rules shared by the attendance import."""

from __future__ import annotations

import hashlib

_ASCII_DIGITS = "0123456789"


def normalise_text(value: str | None) -> str:
    return " ".join((value or "").casefold().split())


def normalise_phone(value: str | None) -> str:
    """Return the last nine digits of an Australian number, or "" if unreadable.

    A letter (including the E of Excel scientific notation) means the value was
    damaged before upload, so no digits can be trusted.
    """
    if not value or any(char.isalpha() for char in value):
        return ""
    digits = "".join(char for char in value if char in _ASCII_DIGITS)
    return digits[-9:] if len(digits) >= 9 else ""


def normalise_email(value: str | None) -> str:
    return (value or "").casefold().strip()


def normalised_name(first: str | None, last: str | None) -> str:
    return normalise_text(f"{first or ''} {last or ''}")


def person_key(
    *,
    record_id: str,
    first: str | None,
    last: str | None,
    mobile: str | None,
    email: str | None,
    corrected_first: str | None,
    corrected_last: str | None,
    corrected_mobile: str | None,
    corrected_email: str | None,
) -> str:
    """Group key for rows that belong to one person.

    Must stay identical to the frozen algorithm in migration 0149. Without a
    readable mobile the typed email keeps people apart; a row with neither gets
    its own key so different people never merge.
    """
    mobile9 = normalise_phone(mobile)
    parts = [
        normalise_text(first),
        normalise_text(last),
        mobile9,
        normalise_text(corrected_first),
        normalise_text(corrected_last),
        normalise_phone(corrected_mobile),
        normalise_email(corrected_email),
    ]
    if mobile9 == "":
        parts.append(normalise_email(email) or record_id)
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()
