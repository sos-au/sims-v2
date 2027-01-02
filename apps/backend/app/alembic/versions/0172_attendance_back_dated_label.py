"""Set back_dated on saved manual attendance by the earlier-day rule.

A manual entry is backdated when its business day is before the centre's day
on which it was saved. For an entry approved from the queue, the day it was
sent counts, not the approval day. A correction copies the value of the first
row in its chain; when that row is missing, the stored value stays. Card
scans, imports and v1 rows are not changed.

Downgrade leaves the data: the earlier values came from the day limit, and a
downgrade must not remove labels that are true.
"""

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from alembic import op
from sqlalchemy import text
from sqlalchemy.engine import Connection

revision = "0172_attendance_back_dated_label"
down_revision = "0171_todays_count_permission"
branch_labels = None
depends_on = None

PAGE = 1000
MAX_CHAIN = 1000
# Frozen here so this revision does not change when the app's zone rule changes.
DEFAULT_ZONE = "Australia/Melbourne"
STATE_ZONES = {
    "VIC": "Australia/Melbourne",
    "NSW": "Australia/Sydney",
    "ACT": "Australia/Sydney",
    "QLD": "Australia/Brisbane",
    "SA": "Australia/Adelaide",
    "WA": "Australia/Perth",
    "TAS": "Australia/Hobart",
    "NT": "Australia/Darwin",
}


class _Row:
    __slots__ = ("centre_id", "business_day", "recorded_at", "corrects", "flagged")

    def __init__(self, centre_id, business_day, recorded_at, corrects, flagged) -> None:
        self.centre_id: str = centre_id
        self.business_day: date | None = _as_date(business_day)
        self.recorded_at: datetime | None = _as_utc(recorded_at)
        self.corrects: str | None = corrects
        self.flagged = bool(flagged)


def _as_date(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if value is None or isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def _as_utc(value) -> datetime | None:
    if value is None:
        return None
    moment = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


def _manual_rows(bind: Connection) -> dict[str, _Row]:
    rows: dict[str, _Row] = {}
    last = ""
    while True:
        page = bind.execute(
            text(
                "SELECT id, centre_id, business_day, recorded_at, corrects_attendance_id, "
                "back_dated FROM sevadar_attendance WHERE source = 'MANUAL' AND id > :last "
                "ORDER BY id LIMIT :page"
            ),
            {"last": last, "page": PAGE},
        ).all()
        for row in page:
            rows[row[0]] = _Row(*row[1:])
        if len(page) < PAGE:
            return rows
        last = page[-1][0]


def _days_back_when_sent(bind: Connection) -> dict[str, int]:
    found = bind.execute(
        text(
            "SELECT attendance_id, days_back FROM attendance_review_entry "
            "WHERE route = 'QUEUED' AND attendance_id IS NOT NULL"
        )
    ).all()
    return {row[0]: int(row[1]) for row in found}


def _zones(bind: Connection) -> dict[str, ZoneInfo]:
    found = bind.execute(text("SELECT id, timezone, state FROM centre")).all()
    return {row[0]: _zone(row[1], row[2]) for row in found}


def _zone(configured: str | None, state: str | None) -> ZoneInfo:
    if configured:
        return ZoneInfo(configured)
    return ZoneInfo(STATE_ZONES.get((state or "").strip().upper(), DEFAULT_ZONE))


def _chain_starts_elsewhere(bind: Connection) -> set[str]:
    """Card scan, import and v1 rows that a correction replaced."""
    found = bind.execute(
        text(
            "SELECT id FROM sevadar_attendance WHERE source != 'MANUAL' AND id IN "
            "(SELECT corrects_attendance_id FROM sevadar_attendance "
            "WHERE corrects_attendance_id IS NOT NULL)"
        )
    ).all()
    return {row[0] for row in found}


def _entered_late(row: _Row, zone: ZoneInfo, sent_days_back: int | None) -> bool:
    if sent_days_back is not None:
        return sent_days_back > 0
    if row.business_day is None or row.recorded_at is None:
        return row.flagged
    return row.business_day < row.recorded_at.astimezone(zone).date()


def _first_row_value(
    row_id: str, rows: dict[str, _Row], own: dict[str, bool], elsewhere: set[str]
) -> bool | None:
    """The first row's value; None when the first row is missing."""
    current = row_id
    for _ in range(MAX_CHAIN):
        row = rows.get(current)
        if row is None:
            return False if current in elsewhere else None
        if row.corrects is None:
            return own[current]
        current = row.corrects
    raise RuntimeError(f"Correction chain from {row_id} is longer than {MAX_CHAIN} rows")


def upgrade() -> None:
    bind = op.get_bind()
    rows = _manual_rows(bind)
    sent = _days_back_when_sent(bind)
    zones = _zones(bind)
    elsewhere = _chain_starts_elsewhere(bind)
    own = {
        row_id: _entered_late(
            row, zones.get(row.centre_id, ZoneInfo(DEFAULT_ZONE)), sent.get(row_id)
        )
        for row_id, row in rows.items()
        if row.corrects is None
    }
    changes = []
    for row_id, row in rows.items():
        value = (
            own[row_id] if row.corrects is None else _first_row_value(row_id, rows, own, elsewhere)
        )
        if value is not None and value != row.flagged:
            changes.append({"id": row_id, "value": int(value)})
    for start in range(0, len(changes), PAGE):
        bind.execute(
            text("UPDATE sevadar_attendance SET back_dated = :value WHERE id = :id"),
            changes[start : start + PAGE],
        )


def downgrade() -> None:
    pass
