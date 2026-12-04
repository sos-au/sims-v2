"""Phone-number normalisation for the Comms Management contact list."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

_DIGITS = frozenset("0123456789")
_SEPARATORS = frozenset("-().")
_MAX_RAW_LENGTH = 64
_MIN_INTERNATIONAL_DIGITS = 8
_MAX_INTERNATIONAL_DIGITS = 15
_AU_NATIONAL_LENGTH = 9
# Checked before the plain `00` rule: no country code starts with 11, so `0011` is always the IDD.
_AU_IDD_PREFIX = "0011"
_AU_MOBILE_LEAD = "4"
_AU_LANDLINE_LEADS = frozenset("2378")


class PhoneKind(str, Enum):
    AU_MOBILE = "AU_MOBILE"
    INTERNATIONAL = "INTERNATIONAL"
    AU_LANDLINE = "AU_LANDLINE"
    DUMMY = "DUMMY"
    INVALID = "INVALID"
    MISSING = "MISSING"


@dataclass(frozen=True)
class NormalisedPhone:
    e164: str | None
    kind: PhoneKind

    @property
    def exportable(self) -> bool:
        return self.kind in (PhoneKind.AU_MOBILE, PhoneKind.INTERNATIONAL)


_MISSING = NormalisedPhone(e164=None, kind=PhoneKind.MISSING)
_INVALID = NormalisedPhone(e164=None, kind=PhoneKind.INVALID)


def normalise_phone(raw: str | int | None) -> NormalisedPhone:
    """Classify a raw phone value and return its E.164 form where one is safe to give."""
    if raw is None:
        return _MISSING
    text = str(raw).strip()
    if not text:
        return _MISSING
    if len(text) > _MAX_RAW_LENGTH:
        return _INVALID
    explicit_plus = text.startswith("+")
    digits = _extract_digits(text[1:] if explicit_plus else text)
    if not digits:
        return _INVALID
    if explicit_plus:
        return _from_country_code(digits)
    if digits.startswith(_AU_IDD_PREFIX):
        return _from_country_code(digits[len(_AU_IDD_PREFIX) :])
    if digits.startswith("00"):
        return _from_country_code(digits[2:])
    return _from_local_form(digits)


def _extract_digits(text: str) -> str | None:
    """Return the ASCII digits, or None when a character is neither digit nor separator."""
    digits: list[str] = []
    for char in text:
        if char in _DIGITS:
            digits.append(char)
        elif not (char.isspace() or char in _SEPARATORS):
            return None
    return "".join(digits)


def _from_country_code(digits: str) -> NormalisedPhone:
    """Handle digits that start with a country code (explicit `+`, `00` or `0011` prefix)."""
    if not digits or digits[0] == "0":
        return _INVALID
    if digits.startswith("610"):
        digits = "61" + digits[3:]
    if digits.startswith("61"):
        return _classify_australian(digits[2:])
    if _MIN_INTERNATIONAL_DIGITS <= len(digits) <= _MAX_INTERNATIONAL_DIGITS:
        return NormalisedPhone(e164="+" + digits, kind=PhoneKind.INTERNATIONAL)
    return _INVALID


def _from_local_form(digits: str) -> NormalisedPhone:
    """Handle digits with no country-code marker; only Australian forms are accepted."""
    if len(digits) == _AU_NATIONAL_LENGTH + 1 and digits[0] == "0":
        return _classify_australian(digits[1:])
    if len(digits) == _AU_NATIONAL_LENGTH:
        return _classify_australian(digits)
    if len(digits) == _AU_NATIONAL_LENGTH + 2 and digits.startswith("61"):
        return _classify_australian(digits[2:])
    return _INVALID


def _classify_australian(national: str) -> NormalisedPhone:
    """Classify the nine digits that follow `+61`."""
    if len(national) != _AU_NATIONAL_LENGTH:
        return _INVALID
    e164 = "+61" + national
    lead = national[0]
    if lead == _AU_MOBILE_LEAD:
        if len(set(national[1:])) == 1:
            return NormalisedPhone(e164=e164, kind=PhoneKind.DUMMY)
        return NormalisedPhone(e164=e164, kind=PhoneKind.AU_MOBILE)
    if lead in _AU_LANDLINE_LEADS:
        return NormalisedPhone(e164=e164, kind=PhoneKind.AU_LANDLINE)
    return _INVALID
