"""Today's count service: cards and slots from today's live attendance rows."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlmodel import Session

from app.models.attendance import SevadarAttendance
from app.models.centre import Centre
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.services.todays_count import todays_breakdown, todays_counts

pytestmark = pytest.mark.unit

MEL = ZoneInfo("Australia/Melbourne")
DAY = date(2026, 12, 24)


def _centre(session: Session) -> Centre:
    centre = Centre(name="Count Centre", code="CNT", state="VIC", timezone="Australia/Melbourne")
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _people(session: Session, centre: Centre, count: int) -> list[str]:
    sangats = [
        Sangat(centre_id=centre.id, first_name="Count", last_name=f"P{i}") for i in range(count)
    ]
    session.add_all(sangats)
    session.flush()
    sevadars = [Sevadar(sangat_id=s.id, status=SevadarStatus.ACTIVE) for s in sangats]
    session.add_all(sevadars)
    session.commit()
    return [s.id for s in sevadars]


def _local(day: date, hhmm: str) -> datetime:
    hour, minute = (int(part) for part in hhmm.split(":"))
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=MEL)


def _row(
    session: Session,
    centre: Centre,
    sevadar_id: str,
    start: datetime | None,
    end: datetime | None = None,
    *,
    day: date = DAY,
    **extra,
) -> SevadarAttendance:
    row = SevadarAttendance(
        sevadar_id=sevadar_id,
        centre_id=centre.id,
        business_day=day,
        start_time=start,
        event_time=start,
        end_time=end,
        **extra,
    )
    session.add(row)
    session.commit()
    return row


def test_cards_count_distinct_sevadars(session: Session) -> None:
    centre = _centre(session)
    a, b, c = _people(session, centre, 3)
    _row(session, centre, a, _local(DAY, "08:00"), _local(DAY, "09:00"))
    _row(session, centre, a, _local(DAY, "10:00"))
    _row(session, centre, b, _local(DAY, "08:15"))
    _row(session, centre, c, _local(DAY, "08:20"), _local(DAY, "08:50"))

    counts = todays_counts(session, centre.id, now=_local(DAY, "11:00"))

    assert (counts.checked_in_today, counts.on_site_now) == (3, 2)
    assert counts.as_of == _local(DAY, "11:00")
    assert counts.as_of.utcoffset() == timedelta(hours=11)


def test_voided_superseded_and_yesterday_left_out(session: Session) -> None:
    centre = _centre(session)
    a, b, c, d = _people(session, centre, 4)
    live = _row(session, centre, a, _local(DAY, "08:00"))
    _row(session, centre, b, _local(DAY, "08:00"), deleted_at=_local(DAY, "08:30"))
    _row(session, centre, c, _local(DAY, "08:00"), superseded_by_id=live.id)
    yesterday = DAY - timedelta(days=1)
    _row(session, centre, d, _local(yesterday, "20:00"), day=yesterday)

    counts = todays_counts(session, centre.id, now=_local(DAY, "09:00"))

    assert (counts.checked_in_today, counts.on_site_now) == (1, 1)


def test_slots_count_every_check_in_and_check_out(session: Session) -> None:
    centre = _centre(session)
    a, b, c = _people(session, centre, 3)
    _row(session, centre, a, _local(DAY, "08:05"), _local(DAY, "08:40"))
    _row(session, centre, a, _local(DAY, "09:10"))
    _row(session, centre, b, _local(DAY, "08:20"))
    _row(session, centre, c, _local(DAY, "08:35"), _local(DAY, "09:05"))

    counts, slots = todays_breakdown(session, centre.id, slot_minutes=30, now=_local(DAY, "09:20"))

    assert [s.slot_start for s in slots] == [
        _local(DAY, "08:00"),
        _local(DAY, "08:30"),
        _local(DAY, "09:00"),
    ]
    assert [s.slot_end for s in slots] == [
        _local(DAY, "08:30"),
        _local(DAY, "09:00"),
        _local(DAY, "09:30"),
    ]
    assert [s.check_ins for s in slots] == [2, 1, 1]
    assert [s.check_outs for s in slots] == [0, 1, 1]
    assert [s.in_progress for s in slots] == [False, False, True]
    assert slots[-1].checked_in_so_far == counts.checked_in_today == 3
    assert slots[-1].currently_on_site == counts.on_site_now == 2


def test_running_columns_by_slot(session: Session) -> None:
    centre = _centre(session)
    people = _people(session, centre, 88)
    rows: dict[str, SevadarAttendance] = {}
    for pid in people[:50]:
        rows[pid] = _row(session, centre, pid, _local(DAY, "08:05"))
    for pid in people[50:80]:
        rows[pid] = _row(session, centre, pid, _local(DAY, "08:35"))
    for pid in people[:5]:
        rows[pid].end_time = _local(DAY, "08:40")
    for pid in people[5:45]:
        rows[pid].end_time = _local(DAY, "09:10")
    session.add_all(rows.values())
    session.commit()
    for pid in people[:2] + people[80:88]:
        _row(session, centre, pid, _local(DAY, "09:05"))

    _counts, slots = todays_breakdown(session, centre.id, slot_minutes=30, now=_local(DAY, "09:20"))

    assert [s.check_ins for s in slots] == [50, 30, 10]
    assert [s.check_outs for s in slots] == [0, 5, 40]
    assert [s.currently_on_site for s in slots] == [50, 75, 45]
    assert [s.checked_in_so_far for s in slots] == [50, 80, 88]


def test_hour_slots(session: Session) -> None:
    centre = _centre(session)
    a, b = _people(session, centre, 2)
    _row(session, centre, a, _local(DAY, "08:05"), _local(DAY, "08:40"))
    _row(session, centre, b, _local(DAY, "08:35"))
    _row(session, centre, a, _local(DAY, "09:10"))

    _counts, slots = todays_breakdown(session, centre.id, slot_minutes=60, now=_local(DAY, "09:20"))

    assert [(s.slot_start, s.slot_end) for s in slots] == [
        (_local(DAY, "08:00"), _local(DAY, "09:00")),
        (_local(DAY, "09:00"), _local(DAY, "10:00")),
    ]
    assert [s.check_ins for s in slots] == [2, 1]
    assert [s.check_outs for s in slots] == [1, 0]


def test_no_rows_returns_zeroes_and_no_slots(session: Session) -> None:
    centre = _centre(session)

    counts, slots = todays_breakdown(session, centre.id, slot_minutes=30, now=_local(DAY, "09:20"))

    assert (counts.checked_in_today, counts.on_site_now, slots) == (0, 0, [])


def test_midnight_rollover(session: Session) -> None:
    centre = _centre(session)
    (a,) = _people(session, centre, 1)
    _row(session, centre, a, _local(DAY, "20:00"))

    next_day = DAY + timedelta(days=1)
    counts, slots = todays_breakdown(
        session, centre.id, slot_minutes=30, now=_local(next_day, "00:05")
    )

    assert (counts.checked_in_today, counts.on_site_now, slots) == (0, 0, [])


@pytest.mark.parametrize(
    ("day", "first", "second", "now"),
    [
        # Clocks go back at 03:00 AEDT: 02:10 happens twice (15:10Z and 16:10Z).
        (
            date(2026, 4, 5),
            datetime(2026, 4, 4, 15, 10, tzinfo=UTC),
            datetime(2026, 4, 4, 16, 10, tzinfo=UTC),
            datetime(2026, 4, 4, 16, 40, tzinfo=UTC),
        ),
        # Clocks go forward at 02:00 AEST: 01:50 AEST, then 03:10 AEDT.
        (
            date(2026, 10, 4),
            datetime(2026, 10, 3, 15, 50, tzinfo=UTC),
            datetime(2026, 10, 3, 16, 10, tzinfo=UTC),
            datetime(2026, 10, 3, 16, 40, tzinfo=UTC),
        ),
    ],
)
def test_dst_start_and_end_days(
    session: Session, day: date, first: datetime, second: datetime, now: datetime
) -> None:
    centre = _centre(session)
    a, b = _people(session, centre, 2)
    _row(session, centre, a, first, day=day)
    _row(session, centre, b, second, day=day)

    _counts, slots = todays_breakdown(session, centre.id, slot_minutes=30, now=now)

    starts = [s.slot_start.astimezone(UTC) for s in slots]
    assert all(b - a == timedelta(minutes=30) for a, b in zip(starts, starts[1:]))
    # Same-zone subtraction ignores offsets, so compare the instants in UTC.
    assert all(
        s.slot_end.astimezone(UTC) - s.slot_start.astimezone(UTC) == timedelta(minutes=30)
        for s in slots
    )
    assert sum(s.check_ins for s in slots) == 2
    assert [s.check_ins for s in slots if s.check_ins] == [1, 1]
    assert all(s.slot_start.tzinfo is not None for s in slots)


def test_odd_times_still_counted(session: Session) -> None:
    centre = _centre(session)
    a, b, c, d = _people(session, centre, 4)
    _row(session, centre, a, _local(DAY, "08:10"))
    no_start = _row(session, centre, b, None)
    no_start.event_time = _local(DAY, "08:20")
    session.add(no_start)
    session.commit()
    _row(session, centre, c, _local(DAY - timedelta(days=1), "23:50"))
    _row(session, centre, d, _local(DAY, "12:00"))

    counts, slots = todays_breakdown(session, centre.id, slot_minutes=30, now=_local(DAY, "09:20"))

    assert counts.checked_in_today == 4
    assert slots[0].slot_start == _local(DAY, "00:00")
    assert slots[0].check_ins == 1
    assert slots[-1].in_progress and slots[-1].check_ins == 1
    assert sum(s.check_ins for s in slots) == 4
    assert slots[-1].checked_in_so_far == counts.checked_in_today


def test_rejects_other_slot_sizes(session: Session) -> None:
    centre = _centre(session)
    with pytest.raises(ValueError):
        todays_breakdown(session, centre.id, slot_minutes=15, now=_local(DAY, "09:00"))


def test_check_out_before_its_check_in_counts_in_the_check_in_slot(session: Session) -> None:
    centre = _centre(session)
    a, b = _people(session, centre, 2)
    _row(session, centre, a, _local(DAY, "09:10"), _local(DAY, "08:40"))
    _row(session, centre, b, _local(DAY, "09:15"))

    counts, slots = todays_breakdown(session, centre.id, slot_minutes=30, now=_local(DAY, "09:20"))

    assert [s.slot_start for s in slots] == [_local(DAY, "09:00")]
    assert [(s.check_ins, s.check_outs, s.currently_on_site) for s in slots] == [(2, 1, 1)]
    assert slots[-1].currently_on_site == counts.on_site_now


def _zones(slots) -> list[tuple[str | None, str | None]]:
    return [(s.slot_start_zone, s.slot_end_zone) for s in slots]


@pytest.mark.parametrize(
    ("slot_minutes", "zones"),
    [
        (
            30,
            [
                (None, "AEDT"),
                ("AEDT", "AEDT"),
                ("AEDT", "AEST"),
                ("AEST", "AEST"),
                ("AEST", None),
                (None, None),
            ],
        ),
        (60, [(None, "AEDT"), ("AEDT", "AEST"), ("AEST", None), (None, None)]),
    ],
)
def test_times_that_happen_twice_carry_the_zone(
    session: Session, slot_minutes: int, zones: list[tuple[str | None, str | None]]
) -> None:
    centre = _centre(session)
    (a,) = _people(session, centre, 1)
    # Clocks go back at 03:00 AEDT (16:00Z): 02:00 to 03:00 happens twice.
    _row(session, centre, a, datetime(2026, 4, 4, 14, 40, tzinfo=UTC), day=date(2026, 4, 5))
    start = 1 if slot_minutes == 30 else 0

    _counts, slots = todays_breakdown(
        session,
        centre.id,
        slot_minutes=slot_minutes,
        now=datetime(2026, 4, 4, 17, 10, tzinfo=UTC),
    )

    assert slots[0].slot_start.strftime("%H:%M") == ("01:30" if start else "01:00")
    assert _zones(slots) == zones


def test_ordinary_and_clocks_forward_days_carry_no_zone(session: Session) -> None:
    centre = _centre(session)
    a, b = _people(session, centre, 2)
    _row(session, centre, a, _local(DAY, "08:05"))
    # Clocks go forward at 02:00 AEST: no time happens twice.
    _row(session, centre, b, datetime(2026, 10, 3, 15, 10, tzinfo=UTC), day=date(2026, 10, 4))

    _c, ordinary = todays_breakdown(session, centre.id, slot_minutes=30, now=_local(DAY, "09:20"))
    _c, forward = todays_breakdown(
        session, centre.id, slot_minutes=30, now=datetime(2026, 10, 3, 17, 10, tzinfo=UTC)
    )

    assert set(_zones(ordinary)) == {(None, None)}
    assert set(_zones(forward)) == {(None, None)}
