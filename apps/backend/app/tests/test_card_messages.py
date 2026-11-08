"""Plain-words refusal helpers."""

from __future__ import annotations

import pytest

from app.models.id_card import IdCardStatus
from app.services.card_messages import (
    STATUS_LABELS,
    CardSubject,
    bulk_refusal,
    refusal,
    sevadar_label,
)

pytestmark = [pytest.mark.unit]


def test_refusal_follows_the_standard() -> None:
    assert refusal("Print as PDF", "the photo is missing", "Add a photo, then try again.") == (
        "Print as PDF cannot be completed because the photo is missing. "
        "Add a photo, then try again."
    )


def test_sevadar_label_with_and_without_card_id() -> None:
    assert sevadar_label("Jane", "Smith", "36914") == "Jane Smith (card 36914)"
    assert sevadar_label("Jane", "Smith", None) == "Jane Smith (no card ID yet)"


def test_subject_wording() -> None:
    subject = CardSubject("Jane", "Smith", "36914")
    assert subject.possessive == "Jane Smith's"
    assert subject.card == "Jane Smith's card (card 36914)"
    assert CardSubject("Jane", "Smith", None).card == "Jane Smith's card"


def test_bulk_refusal_lists_cards_and_fix() -> None:
    text = bulk_refusal(
        "Mark printed",
        [("Jane Smith (card 36914)", "not Active"), ("Raj Kumar (card 3000425)", "Revoked")],
        5,
        "Remove these cards from your selection, then try again.",
    )
    assert text == (
        "Mark printed cannot be completed for 2 of the 5 selected cards. "
        "Jane Smith (card 36914): not Active. Raj Kumar (card 3000425): Revoked. "
        "No cards were changed. Remove these cards from your selection, then try again."
    )


def test_bulk_refusal_caps_the_list_at_ten() -> None:
    problems = [(f"Person {i} (card {i})", "not Active") for i in range(13)]
    text = bulk_refusal("Mark printed", problems, 20, "Fix it, then try again.")
    assert "Person 9 (card 9): not Active." in text
    assert "Person 10" not in text
    assert "and 3 more." in text


def test_every_card_status_has_a_plain_label() -> None:
    assert set(STATUS_LABELS) == {status.value for status in IdCardStatus}
    assert all(label[0].isupper() and "_" not in label for label in STATUS_LABELS.values())
