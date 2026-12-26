"""Today's attendance count: two headline numbers and a breakdown by time slot.

"Today" is the current date in the centre's time zone, and a row counts when its
business day is today. Every live row counts, whichever centre recorded it: a
sevadar on placement at another centre who scans in here is on site here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import func
from sqlmodel import Session, col, select

from app.core.time import as_utc, centre_timezone, utc_now
from app.models.attendance import SevadarAttendance

SLOT_MINUTES: tuple[int, ...] = (30, 60)


@dataclass(frozen=True)
class Counts:
    on_site_now: int
    checked_in_today: int
    as_of: datetime


@dataclass(frozen=True)
class Slot:
    slot_start: datetime
    slot_end: datetime
    check_ins: int
    check_outs: int
    currently_on_site: int
    checked_in_so_far: int
    in_progress: bool
    # Set only when that wall-clock time happens twice today (clocks go back).
    slot_start_zone: str | None = None
    slot_end_zone: str | None = None


@dataclass(frozen=True)
class _Row:
    sevadar_id: str
    start: datetime
    end: datetime | None


@dataclass(frozen=True)
class _Placed:
    sevadar_id: str
    start: int
    end: int | None


def _today_rows(db: Session, day: date) -> list[_Row]:
    row = SevadarAttendance
    # A row with no start time still counts: it falls back to its event time and
    # then to the time it was recorded, so the slots never lose a person.
    start = func.coalesce(row.start_time, row.event_time, row.recorded_at)
    result = db.exec(
        select(row.sevadar_id, start, row.end_time).where(
            row.business_day == day,
            col(row.deleted_at).is_(None),
            col(row.superseded_by_id).is_(None),
        )
    ).all()
    return [
        _Row(sevadar_id, as_utc(begun), as_utc(end) if end else None)
        for sevadar_id, begun, end in result
    ]


def _local_now(db: Session, centre_id: str, now: datetime | None) -> datetime:
    zone = centre_timezone(db, centre_id)
    return (now or utc_now()).astimezone(zone).replace(microsecond=0)


def _counts(rows: list[_Row], as_of: datetime) -> Counts:
    return Counts(
        on_site_now=len({r.sevadar_id for r in rows if r.end is None}),
        checked_in_today=len({r.sevadar_id for r in rows}),
        as_of=as_of,
    )


def todays_counts(db: Session, centre_id: str, *, now: datetime | None = None) -> Counts:
    """People on site now and people checked in since midnight, both distinct."""
    local = _local_now(db, centre_id, now)
    return _counts(_today_rows(db, local.date()), local)


def todays_breakdown(
    db: Session, centre_id: str, *, slot_minutes: int, now: datetime | None = None
) -> tuple[Counts, list[Slot]]:
    """The two numbers plus one slot per ``slot_minutes`` up to the current slot."""
    if slot_minutes not in SLOT_MINUTES:
        raise ValueError(f"slot_minutes must be one of {SLOT_MINUTES}")
    local = _local_now(db, centre_id, now)
    rows = _today_rows(db, local.date())
    return _counts(rows, local), _slots(rows, local, timedelta(minutes=slot_minutes))


def _slots(rows: list[_Row], local_now: datetime, step: timedelta) -> list[Slot]:
    if not rows:
        return []
    zone = local_now.tzinfo
    # Slots step in UTC from local midnight, so a daylight-saving day loses or
    # repeats a wall-clock label but never an instant.
    midnight = datetime.combine(local_now.date(), time(0), tzinfo=zone).astimezone(UTC)
    current = (local_now.astimezone(UTC) - midnight) // step

    def index(moment: datetime) -> int:
        # Times outside today's window land in the first or the current slot.
        return min(max((moment - midnight) // step, 0), current)

    def place(row: _Row) -> _Placed:
        start = index(row.start)
        # A check-out never counts before its own check-in.
        end = max(index(row.end), start) if row.end else None
        return _Placed(row.sevadar_id, start, end)

    placed = [place(r) for r in rows]
    first = min(p.start for p in placed)
    return [
        _slot(placed, i, (midnight + i * step).astimezone(zone), step, i == current)
        for i in range(first, current + 1)
    ]


def _slot(placed: list[_Placed], i: int, start: datetime, step: timedelta, live: bool) -> Slot:
    begun = [p for p in placed if p.start <= i]
    end = (start.astimezone(UTC) + step).astimezone(start.tzinfo)
    return Slot(
        slot_start=start,
        slot_end=end,
        check_ins=sum(1 for p in placed if p.start == i),
        check_outs=sum(1 for p in placed if p.end == i),
        currently_on_site=len({p.sevadar_id for p in begun if p.end is None or p.end > i}),
        checked_in_so_far=len({p.sevadar_id for p in begun}),
        in_progress=live,
        slot_start_zone=_zone_if_repeated(start),
        slot_end_zone=_zone_if_repeated(end),
    )


def _zone_if_repeated(moment: datetime) -> str | None:
    # The day clocks go back, one wall-clock hour happens twice; only the zone
    # name tells its two times apart.
    twin = moment.replace(fold=1 - moment.fold)
    return moment.tzname() if twin.utcoffset() != moment.utcoffset() else None
