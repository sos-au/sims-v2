"""Duplicate candidate ranking regression coverage."""

from __future__ import annotations

import pytest
from sqlmodel import Session

from app.models.centre import Centre
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.services.sangat_identity import (
    emergency_contact_decision,
    find_duplicate_candidates,
    normalise_emergency_contact_key,
    normalise_match_value,
    score_candidate,
)

pytestmark = [pytest.mark.integration, pytest.mark.regression]


@pytest.mark.parametrize(
    ("submitted", "candidate", "expected_high"),
    [
        (
            {"name": "Kuljit Singh", "mobile": "0412 345 678"},
            {"name": "Kuljeet Singh", "mobile": "0412345678"},
            True,
        ),
        (
            {"name": "Asha Singh", "mobile": "0412345678"},
            {"name": "Other Person", "mobile": "0412345678"},
            False,
        ),
    ],
)
def test_high_match_requires_name_and_contact(submitted, candidate, expected_high):
    score = score_candidate(submitted, candidate)
    assert score.is_high is expected_high
    assert isinstance(score.score, int)
    assert 0 <= score.score <= 100


def test_match_values_use_australian_phone_and_email_normalisation():
    assert normalise_match_value("+61 (412) 345-678", "mobile") == "0412345678"
    assert normalise_match_value("  PERSON@Example.COM ", "email") == "person@example.com"
    assert normalise_match_value("Singh,  Asha", "name") == "asha singh"


pytestmark = [pytest.mark.integration, pytest.mark.regression]


def test_duplicate_candidate_limit_is_applied_after_scoring(migrated_session: Session) -> None:
    centre = Centre(name="Identity Centre", code="IDENTITY-1", state="VIC")
    migrated_session.add(centre)
    migrated_session.flush()
    for index in range(200):
        migrated_session.add(
            Sangat(
                id=f"00000000-0000-7000-8000-{index:012d}",
                centre_id=centre.id,
                first_name=f"Person {index}",
                last_name="Kaur",
                gender=GenderEnum.FEMALE,
            )
        )
    target = Sangat(
        id="ffffffff-ffff-7fff-8fff-ffffffffffff",
        centre_id=centre.id,
        first_name="Target",
        last_name="Person",
        gender=GenderEnum.FEMALE,
    )
    migrated_session.add(target)
    migrated_session.add(
        Sevadar(
            sangat_id=target.id,
            status=SevadarStatus.PIPELINE,
            email="target@example.invalid",
        )
    )
    migrated_session.commit()

    candidates = find_duplicate_candidates(
        migrated_session,
        centre_id=centre.id,
        first_name="Different",
        last_name="Name",
        mobile=None,
        email="target@example.invalid",
    )

    assert [candidate.candidate_id for candidate in candidates] == [target.id]


def test_duplicate_candidate_query_ranks_exact_signals_before_limit(
    migrated_session: Session,
) -> None:
    centre = Centre(name="Ranking Centre", code="IDENTITY-2", state="VIC")
    migrated_session.add(centre)
    migrated_session.flush()
    weaker = Sangat(
        id="00000000-0000-7000-8000-000000000001",
        centre_id=centre.id,
        first_name="Target",
        last_name="Person",
        gender=GenderEnum.FEMALE,
    )
    stronger = Sangat(
        id="ffffffff-ffff-7fff-8fff-ffffffffffff",
        centre_id=centre.id,
        first_name="Target",
        last_name="Person",
        mobile="0400 111 222",
        gender=GenderEnum.FEMALE,
    )
    migrated_session.add(weaker)
    migrated_session.add(stronger)
    migrated_session.commit()

    candidates = find_duplicate_candidates(
        migrated_session,
        centre_id=centre.id,
        first_name="Target",
        last_name="Person",
        mobile="0400.111/222",
        limit=1,
    )

    assert len(candidates) == 1
    assert candidates[0].candidate_id == stronger.id
    assert candidates[0].score == 90


def test_duplicate_candidates_include_bounded_fuzzy_name_matches(
    migrated_session: Session,
) -> None:
    centre = Centre(name="Fuzzy Centre", code="IDENTITY-3", state="VIC")
    migrated_session.add(centre)
    migrated_session.flush()
    target = Sangat(
        id="ffffffff-ffff-7fff-8fff-ffffffffffff",
        centre_id=centre.id,
        first_name="Alex",
        last_name="Sample",
        gender=GenderEnum.FEMALE,
    )
    migrated_session.add(target)
    migrated_session.commit()

    candidates = find_duplicate_candidates(
        migrated_session,
        centre_id=centre.id,
        first_name="Alex",
        last_name="Sampl",
        mobile=None,
    )

    assert [candidate.candidate_id for candidate in candidates] == [target.id]
    assert candidates[0].reasons == ("name_phonetic",)


def test_duplicate_contact_key_normalises_name_and_australian_phone() -> None:
    assert normalise_emergency_contact_key({"name": " Alex ", "phone": "+61 (400) 111-222"}) == (
        "alex|0400111222"
    )


def test_duplicate_contact_decisions_match_explicit_raw_contact_payload() -> None:
    decisions = [
        {
            "contact": {"name": "Alex_B", "phone": "0400333444"},
            "decision": "KEEP_EXISTING",
        },
        {
            "contact": {"name": "Straße", "phone": "0400555666"},
            "decision": "USE_SUBMITTED",
        },
    ]

    assert (
        emergency_contact_decision(decisions, {"name": "Alex_B", "phone": "0400333444"})
        == "KEEP_EXISTING"
    )
    assert (
        emergency_contact_decision(decisions, {"name": "STRASSE", "phone": "+61 400 555 666"})
        == "USE_SUBMITTED"
    )


def test_duplicate_contact_decision_handles_non_string_decisions() -> None:
    assert (
        emergency_contact_decision(
            [{"contact": {"name": "Alex", "phone": "0400333444"}, "decision": []}],
            {"name": "Alex", "phone": "0400333444"},
        )
        == "LEAVE_UNCHANGED"
    )


def test_duplicate_contact_decision_precedence_handles_casefold_and_underscore() -> None:
    casefolded_decisions = [
        {
            "contact": {"name": "Straße", "phone": "0400555666"},
            "decision": "KEEP_EXISTING",
        },
        {
            "contact": {"name": "STRASSE", "phone": "+61 400 555 666"},
            "decision": "USE_SUBMITTED",
        },
    ]
    assert (
        emergency_contact_decision(casefolded_decisions, {"name": "strasse", "phone": "0400555666"})
        == "USE_SUBMITTED"
    )

    underscore_decisions = [
        {
            "contact": {"name": "Alex_B", "phone": "0400333444"},
            "decision": "KEEP_EXISTING",
        },
        {
            "contact": {"name": "Alex B", "phone": "0400333444"},
            "decision": "USE_SUBMITTED",
        },
    ]
    assert (
        emergency_contact_decision(underscore_decisions, {"name": "Alex_B", "phone": "0400333444"})
        == "KEEP_EXISTING"
    )


def test_duplicate_contact_key_preserves_underscore_and_casefolds_unicode() -> None:
    assert normalise_emergency_contact_key({"name": " Alex_B ", "phone": "0400 111 222"}) == (
        "alex_b|0400111222"
    )
    assert normalise_emergency_contact_key({"name": "Straße", "phone": "0400 333 444"}) == (
        "strasse|0400333444"
    )


def test_duplicate_candidate_scan_reaches_records_after_legacy_cutoff(
    migrated_session: Session,
) -> None:
    centre = Centre(name="Large Identity Centre", code="IDENTITY-4", state="VIC")
    migrated_session.add(centre)
    migrated_session.flush()
    for index in range(10_001):
        migrated_session.add(
            Sangat(
                id=f"00000000-0000-7000-8000-{index:012d}",
                centre_id=centre.id,
                first_name=f"Unrelated {index}",
                last_name="Kaur",
                gender=GenderEnum.FEMALE,
            )
        )
    target = Sangat(
        id="ffffffff-ffff-7fff-8fff-ffffffffffff",
        centre_id=centre.id,
        first_name="Target",
        last_name="Person",
        mobile="0400 111 222",
        gender=GenderEnum.FEMALE,
    )
    migrated_session.add(target)
    migrated_session.commit()

    candidates = find_duplicate_candidates(
        migrated_session,
        centre_id=centre.id,
        first_name="Target",
        last_name="Person",
        mobile="0400 111 222",
        limit=1,
    )

    assert [candidate.candidate_id for candidate in candidates] == [target.id]
