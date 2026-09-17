"""Deterministic duplicate review contract tests."""

from __future__ import annotations

import pytest
from sqlmodel import Session

from app.models.centre import Centre
from app.models.sangat import GenderEnum, Sangat
from app.services.duplicate_matching import effective_duplicate_threshold, set_global_threshold
from app.services.sangat_identity import record_duplicate_review

pytestmark = [pytest.mark.integration, pytest.mark.regression]


def test_centre_threshold_overrides_global(migrated_session: Session) -> None:
    centre = Centre(name="Threshold Centre", code="THRESHOLD-1", state="VIC")
    migrated_session.add(centre)
    migrated_session.flush()
    set_global_threshold(migrated_session, 80)
    centre.duplicate_match_threshold = 65
    migrated_session.add(centre)
    migrated_session.commit()

    assert effective_duplicate_threshold(migrated_session, centre.id) == 65


def test_duplicate_review_persists_candidates_score_decisions_and_result(
    migrated_session: Session,
) -> None:
    centre = Centre(name="Review Centre", code="REVIEW-1", state="VIC")
    migrated_session.add(centre)
    migrated_session.flush()
    candidate = Sangat(
        centre_id=centre.id, first_name="Synthetic", last_name="Candidate", gender=GenderEnum.FEMALE
    )
    migrated_session.add(candidate)
    migrated_session.commit()
    review = record_duplicate_review(
        migrated_session,
        {
            "centre_id": centre.id,
            "candidate_ids": [candidate.id, "candidate-2"],
            "score": 87,
            "action": "USE_EXISTING",
            "field_decisions": {"name": "KEEP_EXISTING", "mobile": "USE_SUBMITTED"},
            "result_sangat_id": candidate.id,
        },
        actor_id="operator-1",
    )
    migrated_session.commit()

    assert review.candidate_ids == [candidate.id, "candidate-2"]
    assert review.score == 87
    assert review.field_decisions["mobile"] == "USE_SUBMITTED"
    assert review.result_sangat_id == candidate.id
