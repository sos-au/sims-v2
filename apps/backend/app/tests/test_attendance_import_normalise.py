"""Normalisation and person key rules for the attendance import."""

from __future__ import annotations

import pytest

from app.services.attendance_import_normalise import (
    normalise_email,
    normalise_phone,
    normalise_text,
    normalised_name,
    person_key,
)

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("0412 345 678", "412345678"),
        ("+61 412 345 678", "412345678"),
        ("61412345678", "412345678"),
        ("412345678", "412345678"),
        ("12345", ""),
        ("4.12E+08", ""),
        ("4.12e+08", ""),
        ("", ""),
        (None, ""),
    ],
)
def test_normalise_phone_variants(value: str | None, expected: str) -> None:
    assert normalise_phone(value) == expected


def test_normalise_text_email_and_name() -> None:
    assert normalise_text("  Raj   KUMAR ") == "raj kumar"
    assert normalise_email(" Raj@Example.TEST ") == "raj@example.test"
    assert normalised_name(" Raj ", None) == "raj"
    assert normalised_name("Raj", "Kumar") == "raj kumar"


def _key(record_id: str = "rec-a", **overrides: str | None) -> str:
    values: dict[str, str | None] = {
        "first": "Raj",
        "last": "Kumar",
        "mobile": None,
        "email": None,
        "corrected_first": None,
        "corrected_last": None,
        "corrected_mobile": None,
        "corrected_email": None,
    }
    values.update(overrides)
    return person_key(
        record_id=record_id,
        first=values["first"],
        last=values["last"],
        mobile=values["mobile"],
        email=values["email"],
        corrected_first=values["corrected_first"],
        corrected_last=values["corrected_last"],
        corrected_mobile=values["corrected_mobile"],
        corrected_email=values["corrected_email"],
    )


def test_person_key_separates_blank_mobile_rows() -> None:
    assert _key("rec-a") != _key("rec-b")
    assert _key("rec-a", mobile="0412 345 678") == _key("rec-b", mobile="+61412345678")
    assert _key("rec-a", mobile="0412 345 678") != _key(
        "rec-a", mobile="0412 345 678", corrected_first="Rajesh"
    )


def test_person_key_without_mobile_keeps_people_apart_by_email() -> None:
    for mobile in (None, "4.12E+08"):
        raj = _key("rec-a", mobile=mobile, email="raj@example.test")
        other_raj = _key("rec-b", mobile=mobile, email="raj.k@example.test")
        same_raj = _key("rec-c", mobile=mobile, email=" Raj@Example.TEST ")
        assert raj != other_raj
        assert raj == same_raj


def test_person_key_matches_frozen_migration_literals() -> None:
    assert (
        person_key(
            record_id="rec-d",
            first=" Raj ",
            last="KUMAR",
            mobile="+61 412 345 678",
            email=None,
            corrected_first=None,
            corrected_last=None,
            corrected_mobile=None,
            corrected_email=None,
        )
        == "1f11745d90a9c3f3efacef6b5d10f14d912666465932daf9be6c1084bc305d9e"
    )
    assert (
        person_key(
            record_id="rec-d",
            first=" Raj ",
            last="KUMAR",
            mobile="+61 412 345 678",
            email=None,
            corrected_first="Rajesh",
            corrected_last=None,
            corrected_mobile="0412 345 679",
            corrected_email=None,
        )
        == "58449efb83f8927b8deb1f8e5c88c0bbffe0fb5d636e1043b52fb828059ed411"
    )
    email_key = "5f4be30f3d20e48c8609b3d9b8c2ace33c914d7f83e42cbbfbbf8fec4da4d853"
    for mobile in (None, "4.12E+08"):
        assert (
            person_key(
                record_id="rec-d",
                first=" Raj ",
                last="KUMAR",
                mobile=mobile,
                email="Raj@Example.test" if mobile is None else "raj@example.test",
                corrected_first=None,
                corrected_last=None,
                corrected_mobile=None,
                corrected_email=None,
            )
            == email_key
        )
    assert (
        person_key(
            record_id="rec-d",
            first=" Raj ",
            last="KUMAR",
            mobile="",
            email=None,
            corrected_first=None,
            corrected_last=None,
            corrected_mobile=None,
            corrected_email=None,
        )
        == "dae081a6d61cbfd75a8bf219f0468268f54a949a261f9634e577fcba117c5b2a"
    )
