"""Historical SIMS v1 Sevadar identifier contract tests."""

from __future__ import annotations

import pytest

from app.models.centre import AustralianState
from app.services.identifiers import format_simsv1_card_id, parse_simsv1_card_id

pytestmark = pytest.mark.unit


def test_format_simsv1_card_id_uses_the_v1_state_prefix_map() -> None:
    assert format_simsv1_card_id(AustralianState.VIC, 42) == "342"
    assert format_simsv1_card_id("VIC", 42) == "342"
    assert format_simsv1_card_id("ACT", 42) == "2542"
    assert format_simsv1_card_id("unknown", 42) == "9942"
    assert format_simsv1_card_id(None, 42) is None
    assert format_simsv1_card_id("NSW", None) is None


def test_parse_simsv1_card_id_matches_longest_state_prefix() -> None:
    assert parse_simsv1_card_id("342") == ("VIC", 42)
    assert parse_simsv1_card_id("2542") == ("ACT", 42)
    assert parse_simsv1_card_id("99") is None
    assert parse_simsv1_card_id("not-a-card") is None
