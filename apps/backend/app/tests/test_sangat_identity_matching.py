"""Duplicate candidate ranking regression coverage."""

from __future__ import annotations

import pytest
from sqlmodel import Session

from app.models.centre import Centre
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.services.sangat_identity import find_duplicate_candidates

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
            )
        )
    target = Sangat(
        id="ffffffff-ffff-7fff-8fff-ffffffffffff",
        centre_id=centre.id,
        first_name="Target",
        last_name="Person",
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
    )
    stronger = Sangat(
        id="ffffffff-ffff-7fff-8fff-ffffffffffff",
        centre_id=centre.id,
        first_name="Target",
        last_name="Person",
        mobile="0400 111 222",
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
    assert candidates[0].score == 0.9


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
    assert candidates[0].reasons == ("name is highly similar",)
