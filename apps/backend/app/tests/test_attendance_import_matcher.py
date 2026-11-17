"""Import matcher: who is searched, how signals combine, the clear rule and the tag."""

from __future__ import annotations

import random
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event
from sqlmodel import Session, select

from app.models.attendance_intake import TemporaryAttendanceSubject
from app.models.attendance_reconciliation import (
    AttendanceImportBatchCreate,
    AttendanceImportRow,
    AttendanceIntakeRecord,
    AttendanceMatchCandidate,
    AttendanceSubjectKind,
    CandidateState,
    IntakeRecordState,
)
from app.models.base import new_uuid
from app.models.centre import Centre
from app.models.role_enum import Role, permission_id
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import RolePermission, User, UserCentreRole
from app.services import attendance_import_matcher as matcher
from app.services import attendance_reconciliation
from app.services.attendance_import_matcher import (
    RankedCandidate,
    SevadarProfile,
    ValueSet,
    has_likeness,
    is_bulk_acceptable,
    is_clear,
    is_contractor_status,
    load_centre_sevadars,
    rank_candidates,
    run_matching,
    value_sets,
)
from app.services.attendance_import_normalise import (
    normalise_email,
    normalise_phone,
    normalise_text,
    normalised_name,
)

API = "/api/v1/attendance-intake"
FAMILY_MOBILE = "0412 345 678"


def _person(
    person_id: str,
    first: str,
    last: str,
    *,
    mobile: str = "",
    email: str = "",
    status: str = "Active",
) -> SevadarProfile:
    return SevadarProfile(
        id=person_id,
        first=normalise_text(first),
        last=normalise_text(last),
        full=normalised_name(first, last),
        mobile9=normalise_phone(mobile),
        email=normalise_email(email),
        status=status,
        display_name=f"{first} {last}",
    )


def _sets(**fields: str | None) -> list[ValueSet]:
    return value_sets(AttendanceIntakeRecord(**fields))


def _ids(candidates: Sequence[RankedCandidate]) -> list[str]:
    return [candidate.target_id for candidate in candidates]


def _signals(candidates: Sequence[RankedCandidate], target_id: str) -> tuple[str, ...]:
    return next(c.signals for c in candidates if c.target_id == target_id)


# --- pure scoring -----------------------------------------------------------------------------


@pytest.mark.unit
def test_value_sets_add_corrected_set_only_when_a_correction_exists() -> None:
    plain = _sets(raw_first_name=" Raj ", raw_last_name="KUMAR", raw_mobile=FAMILY_MOBILE)
    corrected = _sets(
        raw_first_name="Raj",
        raw_last_name="Kumar",
        raw_mobile=FAMILY_MOBILE,
        raw_email="raj@example.invalid",
        corrected_first_name="Rajesh",
        corrected_mobile="4.12E+08",
    )

    assert plain == [ValueSet("raw", "raj", "kumar", "raj kumar", "412345678", "")]
    assert [values.name for values in corrected] == ["raw", "corrected"]
    # Last name and email fall back to the typed values; a damaged corrected
    # mobile replaces the typed one instead of falling back to it.
    assert corrected[1] == ValueSet(
        "corrected", "rajesh", "kumar", "rajesh kumar", "", "raj@example.invalid"
    )


@pytest.mark.unit
def test_mobile_and_first_name_beats_mobile_only() -> None:
    raj = _person("id-raj", "Raj", "Kumar", mobile=FAMILY_MOBILE, email="raj@example.invalid")
    priya = _person(
        "id-priya", "Priya", "Kumar", mobile=FAMILY_MOBILE, email="family@example.invalid"
    )
    sets = _sets(
        raw_first_name="Raj",
        raw_last_name="Kumar",
        raw_mobile=FAMILY_MOBILE,
        raw_email="family@example.invalid",
    )

    ranked = rank_candidates(sets, [priya, raj])

    assert _ids(ranked) == ["id-raj", "id-priya"]
    assert {"first_name_exact", "mobile_exact"} <= set(ranked[0].signals)
    assert "first_name_exact" not in ranked[1].signals
    assert {"mobile_exact", "email_exact"} <= set(ranked[1].signals)


@pytest.mark.unit
def test_email_and_name_beats_email_only() -> None:
    same_name = _person("id-a", "Asha", "Singh", email="shared@example.invalid")
    other_name = _person("id-b", "Mohan", "Lal", email="shared@example.invalid")

    ranked = rank_candidates(
        _sets(raw_first_name="Asha", raw_last_name="Singh", raw_email="shared@example.invalid"),
        [other_name, same_name],
    )

    assert _ids(ranked) == ["id-a", "id-b"]
    assert ranked[0].score > ranked[1].score
    assert "email_exact" in ranked[1].signals


@pytest.mark.unit
def test_name_only_ranks_below_phone_candidate_with_similar_name() -> None:
    exact_name_only = _person("id-name", "Raj", "Kumar", mobile="0499 999 999")
    phone_similar = _person("id-phone", "Rajesh", "Kumar", mobile=FAMILY_MOBILE)
    email_similar = _person("id-email", "Raju", "Kumar", email="raju@example.invalid")

    ranked = rank_candidates(
        _sets(
            raw_first_name="Raj",
            raw_last_name="Kumar",
            raw_mobile=FAMILY_MOBILE,
            raw_email="raju@example.invalid",
        ),
        [exact_name_only, phone_similar, email_similar],
    )

    assert _ids(ranked)[-1] == "id-name"
    assert _signals(ranked, "id-name") == (
        "first_name_exact",
        "last_name_exact",
        "full_name_similar:1.00",
    )
    assert ranked[-1].score < min(candidate.score for candidate in ranked[:-1])


@pytest.mark.unit
def test_signals_never_mix_value_sets() -> None:
    # A is named by the correction; B owns the typed mobile.
    person_a = _person("id-a", "Sunil", "Arora", mobile="0433 000 111")
    person_b = _person("id-b", "Ravi", "Bedi", mobile=FAMILY_MOBILE)
    sets = _sets(
        raw_first_name="Ravinder",
        raw_last_name="Arora",
        raw_mobile=FAMILY_MOBILE,
        corrected_first_name="Sunil",
    )

    ranked = rank_candidates(sets, [person_a, person_b])

    assert set(_ids(ranked)) == {"id-a", "id-b"}
    for candidate in ranked:
        assert not {"first_name_exact", "mobile_exact"} <= set(candidate.signals)
    assert not is_clear(ranked, [])


@pytest.mark.unit
def test_signals_never_mix_value_sets_for_one_sevadar() -> None:
    # The typed mobile and the corrected first name both point at X, but the
    # correction also replaced the mobile, so neither set has both signals.
    person_x = _person("id-x", "Sunil", "Arora", mobile=FAMILY_MOBILE)
    sets = _sets(
        raw_first_name="Ravi",
        raw_last_name="Arora",
        raw_mobile=FAMILY_MOBILE,
        corrected_first_name="Sunil",
        corrected_mobile="0455 000 222",
    )

    ranked = rank_candidates(sets, [person_x])

    assert len(ranked) == 1
    assert not {"first_name_exact", "mobile_exact"} <= set(ranked[0].signals)
    assert not is_clear(ranked, [])


@pytest.mark.unit
def test_equal_scores_ordered_by_name() -> None:
    zoe = _person("id-a", "Zoe", "Bell", mobile=FAMILY_MOBILE)
    anna = _person("id-b", "Anna", "Bell", mobile=FAMILY_MOBILE)
    mia = _person("id-c", "mia", "Bell", mobile=FAMILY_MOBILE)

    ranked = rank_candidates(_sets(raw_mobile=FAMILY_MOBILE), [zoe, mia, anna])

    assert len({candidate.score for candidate in ranked}) == 1
    assert _ids(ranked) == ["id-b", "id-c", "id-a"]


@pytest.mark.unit
def test_corrected_set_scores_when_better_and_records_its_name() -> None:
    sunil = _person("id-s", "Sunil", "Arora", mobile="0455 000 222")
    sets = _sets(
        raw_first_name="Snil",
        raw_last_name="Arora",
        raw_mobile="0499 000 000",
        corrected_first_name="Sunil",
        corrected_mobile="0455 000 222",
    )

    ranked = rank_candidates(sets, [sunil])

    assert ranked[0].value_set == "corrected"
    assert {"first_name_exact", "mobile_exact"} <= set(ranked[0].signals)


@pytest.mark.unit
def test_keeps_ten_candidates_and_needs_contact_or_close_name() -> None:
    people = [
        _person(f"id-{n:02d}", "Amar", f"Gill{n:02d}", mobile=FAMILY_MOBILE) for n in range(12)
    ]
    people.append(_person("id-far", "Xu", "Zhou"))

    ranked = rank_candidates(_sets(raw_first_name="Amar", raw_mobile=FAMILY_MOBILE), people)

    assert len(ranked) == 10
    assert "id-far" not in _ids(ranked)


@pytest.mark.unit
def test_name_only_candidate_needs_full_name_similarity_085() -> None:
    close = _person("id-close", "Kiran", "Dillon")  # 0.96
    edge = _person("id-edge", "Rajan", "Dhillon")  # 0.85
    below = [
        _person("id-083", "Raj", "Dhillon"),  # 0.83
        _person("id-080", "Tara", "Dhillon"),  # 0.80
        _person("id-075", "Tara", "Dillon"),  # 0.75
        _person("id-069", "Kiran", "Bhullar"),  # 0.69
    ]
    sets = _sets(raw_first_name="Kiran", raw_last_name="Dhillon", raw_mobile="0499 111 222")

    ranked = rank_candidates(sets, [*below, edge, close])

    assert _ids(ranked) == ["id-close", "id-edge"]
    assert "full_name_similar:0.85" in _signals(ranked, "id-edge")
    unrelated = _sets(raw_first_name="Dave", raw_last_name="Courier")
    assert rank_candidates(unrelated, [_person("id-asha", "Asha", "Iyer")]) == []  # 0.48


@pytest.mark.unit
def test_contact_candidate_kept_with_dissimilar_name() -> None:
    by_mobile = _person("id-mobile", "Asha", "Iyer", mobile=FAMILY_MOBILE)
    by_email = _person("id-email", "Mohan", "Lal", email="courier@example.invalid")
    sets = _sets(
        raw_first_name="Dave",
        raw_last_name="Courier",
        raw_mobile=FAMILY_MOBILE,
        raw_email="courier@example.invalid",
    )

    ranked = rank_candidates(sets, [by_mobile, by_email])

    assert sorted(_ids(ranked)) == ["id-email", "id-mobile"]
    # A weak full name below the floor adds no signal and no score.
    assert _signals(ranked, "id-mobile") == ("mobile_exact",)
    assert _signals(ranked, "id-email") == ("email_exact",)
    assert {candidate.score for candidate in ranked} == {matcher.CONTACT_WEIGHT}


@pytest.mark.unit
def test_rank_candidates_equals_a_full_scan() -> None:
    rng = random.Random(22)
    firsts = ["harpreet", "harjeet", "raj", "rajesh", "ravi", "asha", "anita", "amar", "sunil"]
    lasts = ["singh", "kaur", "kumar", "sharma", "gill", "sandhu", "arora"]
    people = [
        _person(
            f"id-{n:04d}",
            rng.choice(firsts),
            rng.choice(lasts),
            mobile=f"04{rng.randrange(0, 40):08d}",
            email=f"p{rng.randrange(0, 40)}@example.invalid",
        )
        for n in range(400)
    ]
    for _ in range(120):
        first = rng.choice(firsts + ["xavier", "john", "harmeet"])
        sets = _sets(
            raw_first_name=first[: rng.randrange(2, len(first) + 1)],
            raw_last_name=rng.choice(lasts + ["", "brown", "sharman", "kumari"]),
            raw_mobile=f"04{rng.randrange(0, 60):08d}",
            raw_email=f"p{rng.randrange(0, 60)}@example.invalid",
            corrected_first_name=rng.choice([None, first]),
        )
        assert rank_candidates(sets, people) == _full_scan(sets, people)


def _full_scan(sets: Sequence[ValueSet], people: Sequence[SevadarProfile]) -> list[RankedCandidate]:
    best: dict[str, matcher._Ranked] = {}
    for values in sets:
        scorer = matcher._SetScorer(values)
        for index, person in enumerate(people):
            item = scorer.score(person, index)
            current = best.get(person.id)
            if item and (current is None or item.candidate.score > current.candidate.score):
                best[person.id] = item
    return [item.candidate for item in sorted(best.values(), key=matcher._order)[:10]]


def _candidate(target_id: str, score: float, *signals: str) -> RankedCandidate:
    return RankedCandidate(target_id=target_id, score=score, signals=signals, value_set="raw")


@pytest.mark.unit
def test_clear_needs_margin_and_no_warning() -> None:
    top = _candidate("a", 0.95, "mobile_exact", "first_name_exact", "full_name_similar:1.00")
    far = _candidate("b", 0.70, "mobile_exact", "full_name_similar:0.60")
    near = _candidate("c", 0.92, "mobile_exact", "full_name_similar:0.90")
    email_close = _candidate("d", 0.80, "email_exact", "full_name_similar:0.85")
    email_loose = _candidate("e", 0.75, "email_exact", "full_name_similar:0.84")
    mobile_only = _candidate("f", 0.80, "mobile_exact", "full_name_similar:0.70")

    assert is_clear([top], [])
    assert is_clear([top, far], [])
    assert not is_clear([top, near], [])
    assert not is_clear([top, _candidate("g", 0.90, "mobile_exact")], [])
    assert is_clear([email_close], [])
    assert not is_clear([email_loose], [])
    assert not is_clear([mobile_only], [])
    assert not is_clear([], [])
    for warning in ("missing_source_id", "ambiguous_dst_checkin", "conflicting_duplicate_in_file"):
        assert not is_clear([top, far], [warning])


@pytest.mark.unit
def test_shared_mobile_family_below_name_floor_is_not_clear() -> None:
    # Full-name likeness to "Asha Singh": 0.53 and 0.67, both below the floor.
    asha = _person("id-asha", "Asha", "Kaur", mobile=FAMILY_MOBILE)
    amrit = _person("id-amrit", "Amrit", "Singh", mobile=FAMILY_MOBILE)
    sets = _sets(raw_first_name="Asha", raw_last_name="Singh", raw_mobile=FAMILY_MOBILE)

    ranked = rank_candidates(sets, [amrit, asha])

    assert _ids(ranked) == ["id-asha", "id-amrit"]
    assert [candidate.score for candidate in ranked] == [0.62, 0.58]
    assert {"first_name_exact", "mobile_exact"} <= set(ranked[0].signals)
    assert not any(s.startswith("full_name_similar") for c in ranked for s in c.signals)
    assert not is_clear(ranked, [])


@pytest.mark.unit
def test_bulk_constants_match_calibration() -> None:
    assert matcher.BULK_ACCEPT_MIN_SCORE == 0.96
    assert matcher.BULK_ACCEPT_MARGIN == 0.10


@pytest.mark.unit
def test_bulk_acceptable_false_until_constants_set(monkeypatch: pytest.MonkeyPatch) -> None:
    top = _candidate("a", 0.95, "mobile_exact", "first_name_exact", "full_name_similar:1.00")
    second = _candidate("b", 0.60, "mobile_exact")
    monkeypatch.setattr(matcher, "BULK_ACCEPT_MIN_SCORE", None)
    monkeypatch.setattr(matcher, "BULK_ACCEPT_MARGIN", None)

    assert is_clear([top, second], [])
    assert not is_bulk_acceptable([top, second], [])

    monkeypatch.setattr(matcher, "BULK_ACCEPT_MIN_SCORE", 0.9)
    assert not is_bulk_acceptable([top, second], [])
    monkeypatch.setattr(matcher, "BULK_ACCEPT_MARGIN", 0.3)
    assert is_bulk_acceptable([top, second], [])
    assert not is_bulk_acceptable([top, second], ["missing_source_id"])
    monkeypatch.setattr(matcher, "BULK_ACCEPT_MARGIN", 0.4)
    assert not is_bulk_acceptable([top, second], [])
    monkeypatch.setattr(matcher, "BULK_ACCEPT_MARGIN", 0.3)
    monkeypatch.setattr(matcher, "BULK_ACCEPT_MIN_SCORE", 0.96)
    assert not is_bulk_acceptable([top, second], [])


@pytest.mark.unit
def test_likeness_and_contractor_status() -> None:
    assert has_likeness([_candidate("a", 0.5, "mobile_exact")])
    assert has_likeness([_candidate("a", 0.5, "email_exact")])
    assert has_likeness([_candidate("a", 0.3, "full_name_similar:0.85")])
    assert not has_likeness([_candidate("a", 0.3, "first_name_exact", "full_name_similar:0.84")])
    assert not has_likeness([])
    for value in ("CONTRACTOR", "contractor ", "Dropping - Delivery", "DROPPING-DELIVERY"):
        assert is_contractor_status(value), value
    for value in (None, "", "SEVADAR", "Visitor", "Delivery"):
        assert not is_contractor_status(value), value


# --- database ---------------------------------------------------------------------------------


def _national_admin(session: Session, username: str) -> User:
    user = User(username=username, email=f"{username}@example.invalid")
    role = session.exec(select(RoleModel).where(RoleModel.name == Role.NATIONAL_ADMIN.value)).one()
    session.add(user)
    session.flush()
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=None))
    session.commit()
    return user


def _world(session: Session) -> tuple[Centre, str]:
    centre = Centre(name="Matcher Centre", code=f"MAT-{new_uuid()[-8:].upper()}", state="VIC")
    session.add(centre)
    session.commit()
    return centre, _national_admin(session, f"matcher-{new_uuid()[:8]}").id


def _sevadar_rows(
    centre_id: str,
    first: str,
    last: str,
    *,
    mobile: str | None = None,
    email: str | None = None,
    status: SevadarStatus = SevadarStatus.ACTIVE,
) -> tuple[Sangat, Sevadar]:
    sangat = Sangat(centre_id=centre_id, first_name=first, last_name=last, mobile=mobile)
    return sangat, Sevadar(sangat_id=sangat.id, status=status, email=email)


def _add_sevadar(session: Session, centre_id: str, first: str, last: str, **kwargs) -> Sevadar:
    sangat, sevadar = _sevadar_rows(centre_id, first, last, **kwargs)
    session.add(sangat)
    session.flush()
    session.add(sevadar)
    session.commit()
    return sevadar


def _row(
    ref: str,
    first: str | None,
    last: str | None,
    mobile: str | None,
    *,
    visitor: str | None = None,
    minute: int = 0,
) -> AttendanceImportRow:
    return AttendanceImportRow(
        source_row_reference=ref,
        first_name=first,
        last_name=last,
        mobile=mobile,
        visitor_status=visitor,
        event_time=datetime(2024, 3, 5, 9, 0, tzinfo=UTC) + timedelta(minutes=minute),
        logical_event_key=f"{ref}@{minute}",
    )


def _upload(
    session: Session, centre_id: str, actor_id: str, rows: list[AttendanceImportRow]
) -> list[AttendanceIntakeRecord]:
    batch = attendance_reconciliation.create_import_batch(
        session,
        body=AttendanceImportBatchCreate(
            centre_id=centre_id,
            source_system="matcher-test",
            source_issuer="matcher-test",
            source_revision=new_uuid(),
            rows=rows,
        ),
        actor_id=actor_id,
    )
    return list(
        session.exec(
            select(AttendanceIntakeRecord)
            .where(AttendanceIntakeRecord.batch_id == batch.id)
            .order_by(AttendanceIntakeRecord.source_row_reference)
        ).all()
    )


def _stored(session: Session, record_id: str) -> list[AttendanceMatchCandidate]:
    return list(
        session.exec(
            select(AttendanceMatchCandidate)
            .where(AttendanceMatchCandidate.intake_record_id == record_id)
            .order_by(AttendanceMatchCandidate.score.desc())
        ).all()
    )


@pytest.mark.integration
def test_matcher_searches_every_status_beyond_500_sevadars(migrated_session: Session) -> None:
    centre, actor_id = _world(migrated_session)
    for n in range(599):
        sangat, sevadar = _sevadar_rows(centre.id, f"Filler{n:03d}", "Person", mobile=f"03{n:08d}")
        migrated_session.add_all([sangat, sevadar])
    migrated_session.commit()
    last = _add_sevadar(
        migrated_session,
        centre.id,
        "Kiran",
        "Dhillon",
        mobile=FAMILY_MOBILE,
        status=SevadarStatus.CLOSED,
    )

    profiles = load_centre_sevadars(migrated_session, centre.id)
    [record] = _upload(
        migrated_session, centre.id, actor_id, [_row("1", "Kiran", "D", FAMILY_MOBILE)]
    )

    assert len(profiles) == 600
    assert max(profile.id for profile in profiles) == last.id
    assert next(p for p in profiles if p.id == last.id).status == "Closed"
    assert record.state == IntakeRecordState.SUGGESTIONS_READY
    top = _stored(migrated_session, record.id)[0]
    assert top.target_id == last.id
    assert top.algorithm_version == "import-match-v3"
    assert top.value_set == "raw"
    assert '"first_name_exact"' in top.signals_json and '"mobile_exact"' in top.signals_json


@pytest.mark.integration
def test_temporary_subjects_are_not_candidates(migrated_session: Session) -> None:
    centre, actor_id = _world(migrated_session)
    migrated_session.add(
        TemporaryAttendanceSubject(
            centre_id=centre.id, first_name="Tara", last_name="Visitor", mobile=FAMILY_MOBILE
        )
    )
    migrated_session.commit()

    [record] = _upload(
        migrated_session, centre.id, actor_id, [_row("1", "Tara", "Visitor", FAMILY_MOBILE)]
    )

    assert record.state == IntakeRecordState.UNMATCHED
    assert _stored(migrated_session, record.id) == []


@pytest.mark.integration
def test_auto_tag_rules(migrated_session: Session) -> None:
    centre, actor_id = _world(migrated_session)
    _add_sevadar(migrated_session, centre.id, "Asha", "Singh", mobile="0400 000 001")

    rows = _upload(
        migrated_session,
        centre.id,
        actor_id,
        [
            _row("1", "Bob", "Builder", "0499 000 001", visitor="CONTRACTOR"),
            _row("2", "Ash", "Sinha", "0499 000 002", visitor="CONTRACTOR"),
            _row("3", "Dave", "Driver", "0400 000 001", visitor="CONTRACTOR"),
            _row("4", "Zed", "Quorn", "0499 000 004", visitor="SEVADAR"),
            _row("5", "Tom", "Courier", "0499 000 005", visitor="Dropping - Delivery"),
            _row("6", "Ashok", "Singh", "0499 000 006", visitor="CONTRACTOR"),
        ],
    )

    tags = [(row.likely_contractor, row.likely_contractor_source) for row in rows]
    assert tags == [
        (True, "AUTO"),
        (True, "AUTO"),
        (False, None),
        (False, None),
        (True, "AUTO"),
        (False, None),
    ]
    # 0.84 is below the floor; at 0.86 the name-only suggestion is a likeness.
    assert _stored(migrated_session, rows[1].id) == []
    [named] = _stored(migrated_session, rows[5].id)
    assert '"full_name_similar:0.86"' in named.signals_json
    assert rows[5].state == IntakeRecordState.SUGGESTIONS_READY
    unmatched = [rows[n].state for n in (0, 1, 3, 4)]
    assert unmatched == [IntakeRecordState.UNMATCHED] * 4


@pytest.mark.integration
def test_run_matching_keeps_operator_tag_and_bumps_version_on_change(
    migrated_session: Session,
) -> None:
    centre, actor_id = _world(migrated_session)
    cleared, auto, kept = _upload(
        migrated_session,
        centre.id,
        actor_id,
        [
            _row("1", "Tom", "Courier", "0499 000 009", visitor="CONTRACTOR"),
            _row("2", "Ann", "Parcel", "0499 000 010", visitor="CONTRACTOR"),
            _row("3", "Lee", "Freight", "0499 000 011", visitor="SEVADAR"),
        ],
    )
    assert (auto.likely_contractor, auto.likely_contractor_source) == (True, "AUTO")
    cleared.likely_contractor, cleared.likely_contractor_source = False, "OPERATOR"
    kept.likely_contractor, kept.likely_contractor_source = True, "OPERATOR"
    migrated_session.commit()
    versions = {row.id: row.row_version for row in (cleared, auto, kept)}

    unchanged = run_matching(
        migrated_session, centre_id=centre.id, record_ids=None, actor_id=actor_id
    )
    migrated_session.commit()
    assert unchanged.rescored == 3
    assert {row.id: row.row_version for row in (cleared, auto, kept)} == versions

    _add_sevadar(migrated_session, centre.id, "Tom", "Courier", mobile="0499 000 009")
    _add_sevadar(migrated_session, centre.id, "Ann", "Parcel", mobile="0499 000 010")
    _add_sevadar(migrated_session, centre.id, "Lee", "Freight", mobile="0499 000 011")
    changed = run_matching(
        migrated_session, centre_id=centre.id, record_ids=None, actor_id=actor_id
    )
    migrated_session.commit()

    assert changed.people_newly_suggested == 3
    for row in (cleared, auto, kept):
        migrated_session.refresh(row)
        assert row.row_version == versions[row.id] + 1
        assert row.state == IntakeRecordState.SUGGESTIONS_READY
    assert (cleared.likely_contractor, cleared.likely_contractor_source) == (False, "OPERATOR")
    assert (auto.likely_contractor, auto.likely_contractor_source) == (False, None)
    assert (kept.likely_contractor, kept.likely_contractor_source) == (True, "OPERATOR")

    again = run_matching(migrated_session, centre_id=centre.id, record_ids=None, actor_id=actor_id)
    migrated_session.commit()
    assert again.people_newly_suggested == 0
    for row in (cleared, auto, kept):
        migrated_session.refresh(row)
        assert row.row_version == versions[row.id] + 1


@pytest.mark.integration
def test_run_matching_scores_each_person_once(
    migrated_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    centre, actor_id = _world(migrated_session)
    _add_sevadar(migrated_session, centre.id, "Asha", "Singh", mobile=FAMILY_MOBILE)
    calls: list[int] = []
    real_rank = matcher.rank_candidates

    def counting_rank(sets, people):
        calls.append(1)
        return real_rank(sets, people)

    monkeypatch.setattr(matcher, "rank_candidates", counting_rank)

    rows = _upload(
        migrated_session,
        centre.id,
        actor_id,
        [_row(f"{n:02d}", "Asha", "Singh", FAMILY_MOBILE, minute=n) for n in range(30)],
    )

    assert len(calls) == 1
    assert {row.state for row in rows} == {IntakeRecordState.SUGGESTIONS_READY}
    assert len({row.person_key for row in rows}) == 1

    result = run_matching(
        migrated_session,
        centre_id=centre.id,
        record_ids=[row.id for row in rows],
        actor_id=actor_id,
    )
    assert len(calls) == 2
    assert result.rescored == 30


@pytest.mark.integration
def test_run_matching_finds_sevadar_registered_later(migrated_session: Session) -> None:
    centre, actor_id = _world(migrated_session)
    [record] = _upload(
        migrated_session, centre.id, actor_id, [_row("1", "Neha", "Grewal", FAMILY_MOBILE)]
    )
    assert record.state == IntakeRecordState.UNMATCHED
    version = record.row_version
    sevadar = _add_sevadar(migrated_session, centre.id, "Neha", "Grewal", mobile=FAMILY_MOBILE)

    result = run_matching(migrated_session, centre_id=centre.id, record_ids=None, actor_id=actor_id)
    migrated_session.commit()

    assert (result.rescored, result.people_newly_suggested) == (1, 1)
    migrated_session.refresh(record)
    assert record.state == IntakeRecordState.SUGGESTIONS_READY
    assert record.row_version == version + 1
    assert [c.target_id for c in _stored(migrated_session, record.id)] == [sevadar.id]


@pytest.mark.integration
def test_algorithm_version_v3_rescores_old_candidates(migrated_session: Session) -> None:
    centre, actor_id = _world(migrated_session)
    neha = _add_sevadar(migrated_session, centre.id, "Neha", "Grewal", mobile=FAMILY_MOBILE)
    weak = _add_sevadar(migrated_session, centre.id, "Kiran", "Bhullar")
    kept, dropped = _upload(
        migrated_session,
        centre.id,
        actor_id,
        [
            _row("1", "Neha", "Grewal", FAMILY_MOBILE),
            _row("2", "Kiran", "Dhillon", "0499 111 222"),
        ],
    )
    assert dropped.state == IntakeRecordState.UNMATCHED
    # Rows scored by import-match-v2: the same suggestion, and a name-only
    # suggestion that the floor no longer allows.
    [current] = _stored(migrated_session, kept.id)
    current.algorithm_version = "import-match-v2"
    migrated_session.add(
        AttendanceMatchCandidate(
            intake_record_id=dropped.id,
            target_kind=AttendanceSubjectKind.PERMANENT,
            target_id=weak.id,
            score=0.2925,
            signals_json='["first_name_exact","full_name_similar:0.69"]',
            algorithm_version="import-match-v2",
            value_set="raw",
            state=CandidateState.SUGGESTED,
        )
    )
    dropped.state = IntakeRecordState.SUGGESTIONS_READY
    migrated_session.commit()
    versions = {row.id: row.row_version for row in (kept, dropped)}

    result = run_matching(migrated_session, centre_id=centre.id, record_ids=None, actor_id=actor_id)
    migrated_session.commit()

    assert (result.rescored, result.people_newly_suggested) == (2, 0)
    [fresh] = _stored(migrated_session, kept.id)
    assert (fresh.target_id, fresh.algorithm_version) == (neha.id, "import-match-v3")
    assert _stored(migrated_session, dropped.id) == []
    for row in (kept, dropped):
        migrated_session.refresh(row)
        assert row.row_version == versions[row.id] + 1
    assert dropped.state == IntakeRecordState.UNMATCHED

    again = run_matching(migrated_session, centre_id=centre.id, record_ids=None, actor_id=actor_id)
    migrated_session.commit()
    assert again.rescored == 2
    for row in (kept, dropped):
        migrated_session.refresh(row)
        assert row.row_version == versions[row.id] + 1


@pytest.mark.integration
def test_run_matching_leaves_a_row_changed_meanwhile(migrated_session: Session) -> None:
    centre, actor_id = _world(migrated_session)
    [record] = _upload(
        migrated_session, centre.id, actor_id, [_row("1", "Neha", "Grewal", FAMILY_MOBILE)]
    )
    version = record.row_version
    record_id = record.id
    _add_sevadar(migrated_session, centre.id, "Neha", "Grewal", mobile=FAMILY_MOBILE)
    fired = False

    def change_row_first(connection, cursor, statement, parameters, context, executemany) -> None:
        nonlocal fired
        if not fired and statement.startswith("UPDATE attendance_intake_record"):
            cursor.execute(
                "UPDATE attendance_intake_record SET row_version = row_version + 1 WHERE id = ?",
                (record_id,),
            )
            fired = True

    engine = migrated_session.get_bind()
    event.listen(engine, "before_cursor_execute", change_row_first)
    try:
        result = run_matching(
            migrated_session, centre_id=centre.id, record_ids=None, actor_id=actor_id
        )
        migrated_session.commit()
    finally:
        event.remove(engine, "before_cursor_execute", change_row_first)

    assert fired
    assert (result.rescored, result.people_newly_suggested) == (0, 0)
    migrated_session.refresh(record)
    assert record.state == IntakeRecordState.UNMATCHED
    assert record.row_version == version + 1
    assert _stored(migrated_session, record.id) == []


# --- route ------------------------------------------------------------------------------------


def _route_user(session: Session, username: str, codes: set[str], centre_id: str) -> User:
    user = User(username=username, email=f"{username}@example.invalid")
    role = RoleModel(name=f"custom-{username}", label=username, owner_centre_id=centre_id)
    session.add_all([user, role])
    session.commit()
    for code in codes:
        session.add(RolePermission(role_id=role.id, permission_id=permission_id(code)))
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre_id))
    session.commit()
    return user


@pytest.mark.unit
@pytest.mark.authorisation_unit
def test_run_matching_route_needs_match_permission(authz_client, session: Session) -> None:
    centre = Centre(name="Matcher Route", code="MAT-ROUTE")
    session.add(centre)
    session.commit()
    admin = _national_admin(session, "matcher-admin")
    reader = _route_user(session, "matcher-reader", {"attendance_import.read"}, centre.id)
    [record] = _upload(session, centre.id, admin.id, [_row("1", "Neha", "Grewal", FAMILY_MOBILE)])
    _add_sevadar(session, centre.id, "Neha", "Grewal", mobile=FAMILY_MOBILE)
    body = {"record_ids": [record.id]}

    authz_client.set_user(reader)
    assert authz_client.post(f"{API}/matching/run", json=body).status_code == 403

    authz_client.set_user(admin)
    response = authz_client.post(f"{API}/matching/run", json=body)
    too_many = authz_client.post(f"{API}/matching/run", json={"record_ids": ["x"] * 10_001})

    assert response.status_code == 200
    assert response.json() == {"rescored": 1, "people_newly_suggested": 1}
    assert too_many.status_code == 422
