"""Phone normaliser tests for Comms Management."""

from __future__ import annotations

import pytest

from app.services.comms_phone import NormalisedPhone, PhoneKind, normalise_phone

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("raw", "expected_e164", "expected_kind"),
    [
        ("0412 345 678", "+61412345678", PhoneKind.AU_MOBILE),
        ("412345678", "+61412345678", PhoneKind.AU_MOBILE),
        ("+61 412 345 678", "+61412345678", PhoneKind.AU_MOBILE),
        ("61412345678", "+61412345678", PhoneKind.AU_MOBILE),
        ("0061412345678", "+61412345678", PhoneKind.AU_MOBILE),
        ("+610412345678", "+61412345678", PhoneKind.AU_MOBILE),
        ("+91 98765 43210", "+919876543210", PhoneKind.INTERNATIONAL),
        ("0398765432", "+61398765432", PhoneKind.AU_LANDLINE),
        ("0400 000 000", "+61400000000", PhoneKind.DUMMY),
        ("0411111111", "+61411111111", PhoneKind.DUMMY),
        ("9876543210", None, PhoneKind.INVALID),
        ("04123", None, PhoneKind.INVALID),
        ("", None, PhoneKind.MISSING),
        (None, None, PhoneKind.MISSING),
        (412345678, "+61412345678", PhoneKind.AU_MOBILE),
    ],
)
def test_normalise_phone(
    raw: str | int | None, expected_e164: str | None, expected_kind: PhoneKind
) -> None:
    result = normalise_phone(raw)

    assert result == NormalisedPhone(e164=expected_e164, kind=expected_kind)


@pytest.mark.parametrize(
    ("raw", "expected_e164", "expected_kind"),
    [
        ("   \t ", None, PhoneKind.MISSING),
        ("(04) 1234-5678", "+61412345678", PhoneKind.AU_MOBILE),
        ("0412.345.678", "+61412345678", PhoneKind.AU_MOBILE),
        ("+61 (0)412 345 678", "+61412345678", PhoneKind.AU_MOBILE),
        ("00 61 412 345 678", "+61412345678", PhoneKind.AU_MOBILE),
        ("0733334444", "+61733334444", PhoneKind.AU_LANDLINE),
        ("+61 2 9876 5432", "+61298765432", PhoneKind.AU_LANDLINE),
        ("0888887777", "+61888887777", PhoneKind.AU_LANDLINE),
        ("0512345678", None, PhoneKind.INVALID),
        ("+61 512 345 678", None, PhoneKind.INVALID),
        ("+61 412 345 67", None, PhoneKind.INVALID),
        ("610412345678", None, PhoneKind.INVALID),
        ("+61400000001", "+61400000001", PhoneKind.AU_MOBILE),
        ("+61 444 444 444", "+61444444444", PhoneKind.DUMMY),
        ("0011 44 20 7946 0000", "+442079460000", PhoneKind.INTERNATIONAL),
        ("0011 61 412 345 678", "+61412345678", PhoneKind.AU_MOBILE),
        ("0011 61 0412 345 678", "+61412345678", PhoneKind.AU_MOBILE),
        ("0011", None, PhoneKind.INVALID),
        ("+1234567", None, PhoneKind.INVALID),
        ("+12345678", "+12345678", PhoneKind.INTERNATIONAL),
        ("+123456789012345", "+123456789012345", PhoneKind.INTERNATIONAL),
        ("+1234567890123456", None, PhoneKind.INVALID),
        ("+0123456789", None, PhoneKind.INVALID),
        ("0000000000", None, PhoneKind.INVALID),
        ("0412 345 678 ext 1", None, PhoneKind.INVALID),
        ("04+12345678", None, PhoneKind.INVALID),
        ("not a number", None, PhoneKind.INVALID),
        pytest.param(
            "\u0664\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668",
            None,
            PhoneKind.INVALID,
            id="non-ascii-digits",
        ),
        pytest.param("0" * 200, None, PhoneKind.INVALID, id="over-long-input"),
    ],
)
def test_normalise_phone_edge_cases(
    raw: str, expected_e164: str | None, expected_kind: PhoneKind
) -> None:
    result = normalise_phone(raw)

    assert result == NormalisedPhone(e164=expected_e164, kind=expected_kind)


def test_exportable_kinds() -> None:
    exportable = {kind for kind in PhoneKind if NormalisedPhone("+1", kind).exportable}

    assert exportable == {PhoneKind.AU_MOBILE, PhoneKind.INTERNATIONAL}
