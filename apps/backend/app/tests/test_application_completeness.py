"""An incomplete Active application names the fields it is missing.

Seven identity fields plus an under-14 guardian contact. Email and current
occupation are optional. ``is_full_application_complete`` returned a bare
boolean, so the route could only say "complete all required fields" without
saying which.
"""

from __future__ import annotations

import pytest
from sqlmodel import Session

from app.models.centre import Centre
from app.models.sangat import GenderEnum, Sangat, TitleEnum
from app.models.sevadar import Sevadar, SevadarStatus
from app.services.pipeline import (
    is_full_application_complete,
    missing_application_fields,
)

pytestmark = [pytest.mark.unit]


def _complete(session: Session, **overrides: object) -> Sevadar:
    centre = Centre(name="Melbourne", code=f"M{id(overrides) % 10000}", state="VIC")
    session.add(centre)
    session.commit()

    sangat_fields: dict[str, object] = {
        "title": TitleEnum.MS,
        "gender": GenderEnum.FEMALE,
        "first_name": "Harpreet",
        "last_name": "Kaur",
        "mobile": "0400111222",
    }
    sevadar_fields: dict[str, object] = {
        "birth_year": 1985,
        "current_occupation": None,
        "email": None,
    }
    for key, value in overrides.items():
        if key in sangat_fields:
            sangat_fields[key] = value
        else:
            sevadar_fields[key] = value

    sangat = Sangat(centre_id=centre.id, **sangat_fields)  # type: ignore[arg-type]
    session.add(sangat)
    session.flush()
    sevadar = Sevadar(
        sangat_id=sangat.id,
        status=SevadarStatus.PIPELINE,
        **sevadar_fields,  # type: ignore[arg-type]
    )
    session.add(sevadar)
    session.commit()
    session.refresh(sevadar)
    return sevadar


def test_a_complete_application_reports_nothing_missing(session: Session) -> None:
    sevadar = _complete(session)
    assert missing_application_fields(session, sevadar.id) == []
    assert is_full_application_complete(session, sevadar.id) is True


@pytest.mark.parametrize(
    ("field", "label"),
    [
        ("title", "Title"),
        ("mobile", "Mobile"),
        ("birth_year", "Birth year"),
    ],
)
def test_a_blank_field_is_named(session: Session, field: str, label: str) -> None:
    sevadar = _complete(session, **{field: None})
    assert missing_application_fields(session, sevadar.id) == [label]
    assert is_full_application_complete(session, sevadar.id) is False


def test_several_blanks_are_all_named_in_field_order(session: Session) -> None:
    sevadar = _complete(session, title=None, mobile=None)
    assert missing_application_fields(session, sevadar.id) == [
        "Title",
        "Mobile",
    ]


def test_whitespace_counts_as_blank(session: Session) -> None:
    sevadar = _complete(session, mobile="   ")
    assert missing_application_fields(session, sevadar.id) == ["Mobile"]


def test_blank_email_and_occupation_do_not_block_active(session: Session) -> None:
    sevadar = _complete(session, email=None, current_occupation="   ")
    assert missing_application_fields(session, sevadar.id) == []
    assert is_full_application_complete(session, sevadar.id) is True


def test_an_under_14_needs_a_guardian_contact(session: Session) -> None:
    from datetime import date

    sevadar = _complete(session, birth_year=date.today().year - 10)
    assert missing_application_fields(session, sevadar.id) == [
        "Parent or guardian emergency contact",
    ]


def test_an_unknown_sevadar_reports_the_record_itself(session: Session) -> None:
    assert missing_application_fields(session, "no-such-sevadar") == ["Sevadar record"]
