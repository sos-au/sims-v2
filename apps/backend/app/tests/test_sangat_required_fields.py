"""A sangat person carries a first name, family name and gender.

v1 required these on every person record. v2 typed them optional on both the
create and update payloads, so an edit could clear what creation asked for and
a blank string passed straight through to a nullable column.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.api.routes.sangat import SangatCreate2, SangatUpdate
from app.api.routes.sevadars import SevadarRegister, SevadarUpdate

pytestmark = [pytest.mark.unit]

BLANKS = ["", "   ", "\t"]
NAME_FIELDS = ["first_name", "last_name"]


def _create(**overrides: object) -> SangatCreate2:
    payload: dict[str, object] = {
        "centre_id": "centre-1",
        "first_name": "Harpreet",
        "last_name": "Kaur",
        "gender": "FEMALE",
        "family_id": "family-1",
    }
    payload.update(overrides)
    return SangatCreate2(**payload)  # type: ignore[arg-type]


@pytest.mark.parametrize("field", NAME_FIELDS)
@pytest.mark.parametrize("blank", BLANKS)
def test_create_rejects_blank_names(field: str, blank: str) -> None:
    with pytest.raises(ValidationError):
        _create(**{field: blank})


@pytest.mark.parametrize("field", NAME_FIELDS)
@pytest.mark.parametrize("blank", BLANKS)
def test_update_rejects_blank_names(field: str, blank: str) -> None:
    with pytest.raises(ValidationError):
        SangatUpdate(**{field: blank})  # type: ignore[arg-type]


@pytest.mark.parametrize("model", [SangatUpdate, SevadarUpdate])
@pytest.mark.parametrize("field", NAME_FIELDS)
def test_edit_rejects_explicit_null_names(
    model: type[SangatUpdate] | type[SevadarUpdate], field: str
) -> None:
    with pytest.raises(ValidationError):
        model(**{field: None})  # type: ignore[call-arg]


@pytest.mark.parametrize("field", NAME_FIELDS)
def test_register_rejects_blank_names(field: str) -> None:
    payload = {
        "centre_id": "centre-1",
        "first_name": "Harpreet",
        "last_name": "Kaur",
        "gender": "FEMALE",
    }
    payload[field] = "   "
    with pytest.raises(ValidationError):
        SevadarRegister(**payload)  # type: ignore[arg-type]


@pytest.mark.parametrize("field", ["gender", "status"])
def test_sevadar_edit_rejects_explicit_null_required_fields(field: str) -> None:
    with pytest.raises(ValidationError):
        SevadarUpdate(**{field: None})  # type: ignore[arg-type]


@pytest.mark.parametrize("field", NAME_FIELDS)
def test_create_rejects_a_missing_name(field: str) -> None:
    payload = {
        "centre_id": "centre-1",
        "first_name": "Harpreet",
        "last_name": "Kaur",
        "gender": "FEMALE",
        "family_id": "family-1",
    }
    payload.pop(field)
    with pytest.raises(ValidationError):
        SangatCreate2(**payload)  # type: ignore[arg-type]


def test_create_requires_a_gender() -> None:
    payload = {
        "centre_id": "centre-1",
        "first_name": "Harpreet",
        "last_name": "Kaur",
        "family_id": "family-1",
    }
    with pytest.raises(ValidationError):
        SangatCreate2(**payload)  # type: ignore[arg-type]


def test_update_rejects_clearing_the_gender() -> None:
    with pytest.raises(ValidationError):
        SangatUpdate(gender=None)


def test_update_rejects_clearing_the_status() -> None:
    with pytest.raises(ValidationError):
        SangatUpdate(status=None)


def test_names_are_stored_trimmed() -> None:
    created = _create(first_name="  Harpreet  ", last_name="  Kaur  ")
    assert created.first_name == "Harpreet"
    assert created.last_name == "Kaur"
    assert SangatUpdate(first_name="  Harpreet  ").first_name == "Harpreet"


def test_an_omitted_field_still_makes_a_partial_edit() -> None:
    """PATCH semantics hold: only the supplied keys are validated."""
    update = SangatUpdate(mobile="0400111222")
    assert "first_name" not in update.model_fields_set
    assert "gender" not in update.model_fields_set
    assert "status" not in update.model_fields_set


def test_optional_fields_stay_clearable() -> None:
    update = SangatUpdate(middle_name="", comments="")
    assert update.middle_name == ""
    assert update.comments == ""
