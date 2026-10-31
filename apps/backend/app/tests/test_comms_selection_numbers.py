"""Comms Management list entries, phone rules, ordering and number ownership."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import event
from sqlmodel import Session

from app.models.attendance import SevadarAttendance
from app.models.comms import CommsAudience, CommsListEntry, ListKind, TargetKind
from app.models.id_card import IdCard, IdCardStatus
from app.models.sangat import Sangat, SangatStatus
from app.models.seva import Seva
from app.models.sevadar import Sevadar, SevadarStatus
from app.services.comms_phone import PhoneKind, normalise_phone
from app.services.comms_selection import (
    ActionNeeded,
    SelectedNumber,
    SelectionResult,
    evaluate_audience,
    select_cohort,
)
from app.tests.test_comms_selection_cohort import AS_OF, MONDAY, _at, _naive_utc, _World

pytestmark = pytest.mark.unit


class _NumbersWorld(_World):
    """Cohort builder with list entries, ID cards and alternate phones."""

    def card(self, sevadar: Sevadar, code: str) -> None:
        self.session.add(
            IdCard(
                centre_id=self.centre.id,
                sevadar_id=sevadar.id,
                card_code=code,
                status=IdCardStatus.ACTIVE,
                active_key=sevadar.id,
                issued_at=datetime(2026, 1, 1, 12, 0, 0),
            )
        )
        self.session.commit()

    def no_card(self, sevadar: Sevadar, created_at: datetime) -> None:
        sevadar.simsv1_card_id = None
        sevadar.created_at = created_at
        self.session.add(sevadar)
        self.session.commit()

    def alt_phone(self, sevadar: Sevadar, raw: str) -> None:
        sangat = self.session.get(Sangat, sevadar.sangat_id)
        assert sangat is not None
        sangat.alt_phone = raw
        self.session.add(sangat)
        self.session.commit()

    def entry(
        self,
        audience: CommsAudience,
        list_kind: ListKind,
        *,
        sevadar: Sevadar | None = None,
        phone: str | None = None,
        created_at: datetime | None = None,
        removed: bool = False,
    ) -> None:
        # The route stores list numbers in normalised E.164 form.
        e164 = None if phone is None else normalise_phone(phone).e164
        target = sevadar.id if sevadar is not None else e164
        entry = CommsListEntry(
            audience_id=audience.id,
            list_kind=list_kind.value,
            target_kind=(TargetKind.SEVADAR if sevadar is not None else TargetKind.NUMBER).value,
            sevadar_id=None if sevadar is None else sevadar.id,
            phone_e164=e164,
            reason="Test record",
            removed_at=datetime(2026, 2, 1, tzinfo=UTC) if removed else None,
            active_key=None if removed else f"{audience.id}:{list_kind.value}:{target}",
        )
        if created_at is not None:
            entry.created_at = created_at
        self.session.add(entry)
        self.session.commit()


@pytest.fixture
def world(session: Session) -> _NumbersWorld:
    return _NumbersWorld(session)


def _number(
    e164: str, sevadar: Sevadar | None, card: int | None, name: str | None, source: str
) -> SelectedNumber:
    return SelectedNumber(
        e164=e164,
        sevadar_id=None if sevadar is None else sevadar.id,
        card_number=card,
        name=name,
        source=source,
    )


def _reasons(result: SelectionResult) -> dict[str, tuple[bool, str]]:
    return {outcome.sevadar_id: (outcome.kept, outcome.reason) for outcome in result.outcomes}


def _assert_one_outcome_each(result: SelectionResult) -> None:
    ids = [outcome.sevadar_id for outcome in result.outcomes]
    assert len(ids) == len(set(ids))


def test_sort_by_card_number_then_no_card_by_created_at(
    session: Session, world: _NumbersWorld
) -> None:
    card_900 = world.sevadar("Card Nine Hundred", world.pool, mobile="0412 000 101")
    world.card(card_900, "VIC-0900")
    card_102 = world.sevadar("Card One Hundred Two", world.pool, mobile="0412 000 102")
    newer = world.sevadar("No Card Newer", world.pool, mobile="0412 000 103")
    world.no_card(newer, datetime(2026, 2, 1, tzinfo=UTC))
    older = world.sevadar("No Card Older", world.pool, mobile="0412 000 104")
    world.no_card(older, datetime(2026, 1, 1, tzinfo=UTC))
    card_7 = world.sevadar("Card Seven", world.pool, mobile="0412 000 105")
    world.card(card_7, "VIC-0007")
    same_time = datetime(2026, 3, 1, tzinfo=UTC)
    tied = [
        world.sevadar(f"No Card Tied {n}", world.pool, mobile=f"0412 000 10{n}") for n in (6, 7)
    ]
    for sevadar in tied:
        world.no_card(sevadar, same_time)

    result = evaluate_audience(session, world.audience(attendance_enabled=False), as_of=AS_OF)

    tied_ids = sorted(sevadar.id for sevadar in tied)
    expected = [card_7.id, card_102.id, card_900.id, older.id, newer.id, *tied_ids]
    assert [number.sevadar_id for number in result.numbers] == expected
    assert [member.sevadar_id for member in result.members] == expected
    assert [number.card_number for number in result.numbers] == [
        7,
        102,
        900,
        None,
        None,
        None,
        None,
    ]
    assert {number.source for number in result.numbers} == {"MOBILE"}
    assert result.action_needed == []


def test_number_exclusion_removes_every_holder(session: Session, world: _NumbersWorld) -> None:
    stored_e164 = world.sevadar("Stored E164", world.pool, mobile="+61412345678")
    stored_local = world.sevadar("Stored Local", world.pool, mobile="0412345678")
    control = world.sevadar("Control", world.pool, mobile="0412 000 111")
    audience = world.audience(attendance_enabled=False)
    world.entry(audience, ListKind.EXCLUDE, phone="0412 345 678")
    world.entry(audience, ListKind.EXCLUDE, phone="0412 000 111", removed=True)

    result = evaluate_audience(session, audience, as_of=AS_OF)

    assert result.numbers == [
        _number("+61412000111", control, 103, "Test Sevadar Control", "MOBILE")
    ]
    assert [member.sevadar_id for member in result.members] == [control.id]
    reasons = _reasons(result)
    assert reasons[stored_e164.id] == (False, "Mobile on exclusion list")
    assert reasons[stored_local.id] == (False, "Mobile on exclusion list")
    assert reasons[control.id] == (True, "Kept")
    _assert_one_outcome_each(result)


def test_inclusion_bypasses_every_rule(session: Session, world: _NumbersWorld) -> None:
    outsider = world.sevadar(
        "Outsider",
        status=SevadarStatus.ON_BREAK,
        member_status=SangatStatus.OPTOUT,
        centre=world.other_centre(),
        mobile="0412 000 301",
    )
    excluded = world.sevadar("Excluded Pool", world.pool, mobile="0412 000 302")
    attended = world.sevadar("Attended Pool", world.pool, mobile="0412 000 303")
    world.attend(attended, _at(MONDAY, 9, 0))
    not_included = world.sevadar("Not Included", world.pool, mobile="0412 000 304")
    audience = world.audience()
    world.entry(audience, ListKind.EXCLUDE, phone="0412 000 301")
    world.exclude(audience, excluded)
    for sevadar in (outsider, excluded, attended):
        world.entry(audience, ListKind.INCLUDE, sevadar=sevadar)

    result = evaluate_audience(session, audience, as_of=AS_OF)

    assert result.numbers == [
        _number("+61412000301", outsider, 101, "Test Sevadar Outsider", "MOBILE"),
        _number("+61412000302", excluded, 102, "Test Sevadar Excluded Pool", "MOBILE"),
        _number("+61412000303", attended, 103, "Test Sevadar Attended Pool", "MOBILE"),
    ]
    assert all(member.via_inclusion for member in result.members)
    assert [member.counted_days for member in result.members] == [0, 0, 1]
    reasons = _reasons(result)
    for sevadar in (outsider, excluded, attended):
        assert reasons[sevadar.id] == (True, "Included")
    assert reasons[not_included.id] == (False, "Below attendance threshold")
    assert len(result.outcomes) == 4
    _assert_one_outcome_each(result)


def test_included_sevadar_with_invalid_mobile_goes_to_action_needed(
    session: Session, world: _NumbersWorld
) -> None:
    included = world.sevadar("Included Invalid", mobile="12345")
    audience = world.audience()
    world.entry(audience, ListKind.INCLUDE, sevadar=included)

    result = evaluate_audience(session, audience, as_of=AS_OF)

    assert result.numbers == []
    assert result.members == []
    assert result.action_needed == [
        ActionNeeded(
            card_number=101,
            sevadar_id=included.id,
            name="Test Sevadar Included Invalid",
            kind=PhoneKind.INVALID,
        )
    ]
    assert _reasons(result) == {included.id: (False, "Mobile not valid")}


def test_number_inclusion_sorts_after_sevadars(session: Session, world: _NumbersWorld) -> None:
    first = world.sevadar("First", world.pool, mobile="0412 000 501")
    second = world.sevadar("Second", world.pool, mobile="0412 000 502")
    audience = world.audience(attendance_enabled=False)
    world.entry(
        audience,
        ListKind.INCLUDE,
        phone="+44 7700 900501",
        created_at=datetime(2026, 3, 2, tzinfo=UTC),
    )
    world.entry(
        audience,
        ListKind.INCLUDE,
        phone="0412 000 503",
        created_at=datetime(2026, 3, 1, tzinfo=UTC),
    )
    world.entry(
        audience,
        ListKind.INCLUDE,
        phone="0412 000 502",
        created_at=datetime(2026, 2, 1, tzinfo=UTC),
    )

    result = evaluate_audience(session, audience, as_of=AS_OF)

    assert result.numbers == [
        _number("+61412000501", first, 101, "Test Sevadar First", "MOBILE"),
        _number("+61412000502", second, 102, "Test Sevadar Second", "MOBILE"),
        _number("+61412000503", None, None, None, "INCLUDED_NUMBER"),
        _number("+447700900501", None, None, None, "INCLUDED_NUMBER"),
    ]
    assert len(result.outcomes) == 2


def test_missing_invalid_landline_dummy_go_to_action_needed(
    session: Session, world: _NumbersWorld
) -> None:
    missing = world.sevadar("Missing", world.pool)
    invalid = world.sevadar("Invalid", world.pool, mobile="12345")
    landline = world.sevadar("Landline", world.pool, mobile="03 9000 0101")
    dummy = world.sevadar("Dummy", world.pool, mobile="0400 000 000")

    result = evaluate_audience(session, world.audience(attendance_enabled=False), as_of=AS_OF)

    assert result.numbers == []
    assert result.members == []
    assert [(row.sevadar_id, row.card_number, row.kind) for row in result.action_needed] == [
        (missing.id, 101, PhoneKind.MISSING),
        (invalid.id, 102, PhoneKind.INVALID),
        (landline.id, 103, PhoneKind.AU_LANDLINE),
        (dummy.id, 104, PhoneKind.DUMMY),
    ]
    assert result.action_needed[0].name == "Test Sevadar Missing"
    reasons = _reasons(result)
    assert reasons[missing.id] == (False, "Mobile missing")
    assert reasons[invalid.id] == (False, "Mobile not valid")
    assert reasons[landline.id] == (False, "Mobile is a landline")
    assert reasons[dummy.id] == (False, "Mobile is a dummy number")
    _assert_one_outcome_each(result)


def test_shared_number_owned_by_lowest_card(session: Session, world: _NumbersWorld) -> None:
    first = world.sevadar("Shares First", world.pool, mobile="0412 000 701")
    second = world.sevadar("Shares Second", world.pool, mobile="+61 412 000 701")
    lowest = world.sevadar("Lowest Card", world.pool, mobile="61412000701")
    world.card(lowest, "VIC-0005")
    no_card_owner = world.sevadar("No Card Owner", world.pool, mobile="0412 000 702")
    world.no_card(no_card_owner, datetime(2026, 1, 1, tzinfo=UTC))
    no_card_sharer = world.sevadar("No Card Sharer", world.pool, mobile="0412 000 702")
    world.no_card(no_card_sharer, datetime(2026, 2, 1, tzinfo=UTC))

    result = evaluate_audience(session, world.audience(attendance_enabled=False), as_of=AS_OF)

    assert result.numbers == [
        _number("+61412000701", lowest, 5, "Test Sevadar Lowest Card", "MOBILE"),
        _number("+61412000702", no_card_owner, None, "Test Sevadar No Card Owner", "MOBILE"),
    ]
    reasons = _reasons(result)
    assert reasons[first.id] == (False, "Shares number with card 5")
    assert reasons[second.id] == (False, "Shares number with card 5")
    assert reasons[no_card_sharer.id] == (False, "Shares number with a sevadar with no card")
    assert [member.sevadar_id for member in result.members] == [lowest.id, no_card_owner.id]
    _assert_one_outcome_each(result)


def test_international_alternate_replaces_duplicate_mobile(
    session: Session, world: _NumbersWorld
) -> None:
    owner = world.sevadar("Owner", world.pool, mobile="0412 000 801")
    sharer = world.sevadar("Sharer", world.pool, mobile="0412 000 801")
    world.alt_phone(sharer, "+44 7700 900801")

    result = evaluate_audience(session, world.audience(attendance_enabled=False), as_of=AS_OF)

    assert result.numbers == [
        _number("+61412000801", owner, 101, "Test Sevadar Owner", "MOBILE"),
        _number("+447700900801", sharer, 102, "Test Sevadar Sharer", "ALTERNATE"),
    ]
    assert _reasons(result)[sharer.id] == (True, "Kept")


def test_alternate_not_used_when_excluded_or_owned(session: Session, world: _NumbersWorld) -> None:
    owner = world.sevadar("Owner", world.pool, mobile="0412 000 901")
    alt_owner = world.sevadar("Alternate Owner", world.pool, mobile="+44 7700 900902")
    owned_alt = world.sevadar("Owned Alternate", world.pool, mobile="0412 000 901")
    world.alt_phone(owned_alt, "+44 7700 900902")
    excluded_alt = world.sevadar("Excluded Alternate", world.pool, mobile="0412 000 901")
    world.alt_phone(excluded_alt, "+44 7700 900903")
    au_alt = world.sevadar("Australian Alternate", world.pool, mobile="0412 000 901")
    world.alt_phone(au_alt, "0412 000 904")
    included_alt = world.sevadar("Included Alternate", world.pool, mobile="0412 000 901")
    world.alt_phone(included_alt, "+44 7700 900903")
    audience = world.audience(attendance_enabled=False)
    world.entry(audience, ListKind.EXCLUDE, phone="+44 7700 900903")
    world.entry(audience, ListKind.INCLUDE, sevadar=included_alt)

    result = evaluate_audience(session, audience, as_of=AS_OF)

    assert result.numbers == [
        _number("+61412000901", owner, 101, "Test Sevadar Owner", "MOBILE"),
        _number("+447700900902", alt_owner, 102, "Test Sevadar Alternate Owner", "MOBILE"),
        _number("+447700900903", included_alt, 106, "Test Sevadar Included Alternate", "ALTERNATE"),
    ]
    reasons = _reasons(result)
    for sevadar in (owned_alt, excluded_alt, au_alt):
        assert reasons[sevadar.id] == (False, "Shares number with card 101")
    assert reasons[included_alt.id] == (True, "Included")
    _assert_one_outcome_each(result)


def test_step_counts_cover_every_step(session: Session, world: _NumbersWorld) -> None:
    world.sevadar("Owner", world.pool, mobile="0412 000 601")
    world.sevadar("Sharer", world.pool, mobile="0412 000 601")
    world.sevadar("Number Excluded", world.pool, mobile="0412 000 602")
    world.sevadar("Dummy", world.pool, mobile="0400 000 000")
    outsider = world.sevadar("Outsider", mobile="0412 000 603")
    audience = world.audience(attendance_enabled=False)
    world.entry(audience, ListKind.INCLUDE, sevadar=outsider)
    world.entry(audience, ListKind.EXCLUDE, phone="0412 000 602")
    world.entry(audience, ListKind.INCLUDE, phone="0412 000 604")

    result = evaluate_audience(session, audience, as_of=AS_OF)

    cohort_steps = [
        ("Team membership", 4),
        ("Sevadar exclusions", 4),
        ("Attendance", 4),
        ("Sevadar status", 4),
        ("Member status", 4),
        ("Member centre", 4),
    ]
    assert result.step_counts == [
        *cohort_steps,
        ("Inclusions added", 5),
        ("Number exclusions", 4),
        ("Exportable mobile", 3),
        ("Unique numbers", 3),
    ]
    assert select_cohort(session, audience, as_of=AS_OF).step_counts == cohort_steps


def _bulk_pool_cohort(session: Session, world: _NumbersWorld, size: int) -> None:
    moment = _naive_utc(_at(MONDAY, 9, 0))
    for index in range(size):
        sangat = Sangat(
            centre_id=world.centre.id,
            first_name="Test",
            last_name=f"Sevadar Bulk {index}",
            status=SangatStatus.ACTIVE,
            mobile=f"04120{index:05d}",
        )
        sevadar = Sevadar(
            sangat_id=sangat.id, status=SevadarStatus.ACTIVE, simsv1_card_id=f"V{1000 + index}"
        )
        session.add_all(
            [
                sangat,
                sevadar,
                Seva(sevadar_id=sevadar.id, event_id=world.event.id, seva_area_id=world.pool.id),
                SevadarAttendance(
                    sevadar_id=sevadar.id,
                    centre_id=world.centre.id,
                    business_day=MONDAY,
                    event_time=moment,
                    start_time=moment,
                ),
            ]
        )
    session.commit()


def test_large_cohort_uses_bounded_queries(session: Session, world: _NumbersWorld) -> None:
    _bulk_pool_cohort(session, world, 1200)
    audience = world.audience()
    statements: list[str] = []

    def count(conn, cursor, statement, parameters, context, executemany) -> None:
        statements.append(statement)

    engine = session.get_bind()
    event.listen(engine, "before_cursor_execute", count)
    try:
        result = evaluate_audience(session, audience, as_of=AS_OF)
    finally:
        event.remove(engine, "before_cursor_execute", count)

    assert len(statements) < 20, f"{len(statements)} statements"
    assert len(result.numbers) == 1200
    assert result.numbers[0].card_number == 1000
    assert result.action_needed == []
