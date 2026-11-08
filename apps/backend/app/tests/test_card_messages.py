"""Plain-words refusal helpers."""

from __future__ import annotations

import logging

import pytest

from app.models.id_card import IdCardStatus
from app.services import card_messages
from app.services.card_messages import (
    STATUS_LABELS,
    CardProblem,
    CardSubject,
    bulk_refusal,
    problems_text,
    refusal,
    render_problem,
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
    assert "3 more selected cards also have problems." in text
    assert "and 3 more" not in text


def test_bulk_refusal_overflow_of_one_is_singular() -> None:
    problems = [(f"Person {i} (card {i})", "not Active") for i in range(11)]
    text = bulk_refusal("Mark printed", problems, 20, "Fix it, then try again.")
    assert "1 more selected card also has a problem." in text
    assert "1 more selected cards" not in text


def test_every_card_status_has_a_plain_label() -> None:
    assert set(STATUS_LABELS) == {status.value for status in IdCardStatus}
    assert all(label[0].isupper() and "_" not in label for label in STATUS_LABELS.values())


def _problem(name: str, card_id: str, short: str, bulk_fix: str) -> CardProblem:
    return CardProblem(
        status_code=409,
        subject=CardSubject(name, "Smith", card_id),
        reason="r",
        fix="f",
        short=short,
        bulk_fix=bulk_fix,
    )


def test_bulk_refusal_takes_the_outcome_sentence() -> None:
    text = bulk_refusal(
        "Print as PDF", [("A (card 1)", "x")], 20, "Fix it.", "No cards were printed."
    )
    assert text == (
        "Print as PDF cannot be completed for 1 of the 20 selected cards. A (card 1): x. "
        "No cards were printed. Fix it."
    )


def test_problems_text_gives_each_distinct_fix_its_own_sentence() -> None:
    problems = [
        _problem("Jane", "1", "not Active", "Remove the cards that cannot be marked printed."),
        _problem("Raj", "2", "print format not known", "Choose PDF, Badgy or Not known."),
        _problem("Amy", "3", "not Active", "Remove the cards that cannot be marked printed."),
    ]
    assert problems_text("Mark printed", problems, 5) == (
        "Mark printed cannot be completed for 3 of the 5 selected cards. "
        "Jane Smith (card 1): not Active. Raj Smith (card 2): print format not known. "
        "Amy Smith (card 3): not Active. No cards were changed. "
        "Remove the cards that cannot be marked printed. Choose PDF, Badgy or Not known. "
        "Then try again."
    )


def test_card_problem_single_text_and_fields() -> None:
    problem = CardProblem(
        status_code=422,
        subject=CardSubject("Jane", "Smith", "36914"),
        reason="the photo is missing",
        fix="Add a photo, then try again.",
        short="no photo",
        bulk_fix="Add photos.",
    )
    assert problem.status_code == 422
    assert problem.single_text("Print as PDF") == (
        "Print as PDF cannot be completed because the photo is missing. "
        "Add a photo, then try again."
    )


def test_render_problem_hides_technical_text_and_logs_it(caplog, monkeypatch) -> None:
    # Alembic's fileConfig (run by migration tests earlier in the session)
    # disables loggers that already exist; this test needs this module's logger.
    monkeypatch.setattr(logging.getLogger(card_messages.__name__), "disabled", False)
    with caplog.at_level(logging.WARNING):
        text = render_problem("Print for Badgy", "Badgy local extraction root must be absolute.")
    assert text == (
        "Print for Badgy cannot be completed because SIMS could not make the file. "
        "Ask the system administrator to check the server log, then try again."
    )
    assert "extraction root" not in text
    assert "extraction root" in caplog.text
