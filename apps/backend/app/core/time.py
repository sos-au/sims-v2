"""Time helpers and UTC persistence type."""

from datetime import UTC, date, datetime
from enum import Enum
from zoneinfo import ZoneInfo

from sqlalchemy import DateTime, text
from sqlalchemy.engine import Dialect
from sqlalchemy.types import TypeDecorator
from sqlmodel import Session

_STATE_TIMEZONES = {
    "VIC": "Australia/Melbourne",
    "NSW": "Australia/Sydney",
    "ACT": "Australia/Sydney",
    "QLD": "Australia/Brisbane",
    "SA": "Australia/Adelaide",
    "WA": "Australia/Perth",
    "TAS": "Australia/Hobart",
    "NT": "Australia/Darwin",
}


def timezone_for_state(state: str | Enum | None) -> str:
    value = state.value if isinstance(state, Enum) else state
    return _STATE_TIMEZONES.get(value, "Australia/Melbourne")


class UTCDateTime(TypeDecorator[datetime]):
    """Store canonical UTC while exposing aware datetimes to Python code."""

    impl = DateTime
    cache_ok = True

    def load_dialect_impl(self, dialect: Dialect):
        return dialect.type_descriptor(DateTime(timezone=True))

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value
        return aware.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value
        return aware.astimezone(UTC)


def utc_now() -> datetime:
    return datetime.now(UTC)


def as_utc(value: datetime) -> datetime:
    """Return an aware UTC instant, treating naive values as UTC."""
    aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value
    return aware.astimezone(UTC)


def utc_now_naive() -> datetime:
    """Return canonical UTC for raw SQL and legacy storage bindings."""
    return utc_now().replace(tzinfo=None)


def centre_timezone(db: Session, centre_id: str) -> ZoneInfo:
    row = db.execute(
        text("SELECT timezone, state FROM centre WHERE id = :id"), {"id": centre_id}
    ).first()
    configured = (row[0] if row else None) or ""
    if configured:
        return ZoneInfo(configured)
    state = ((row[1] if row else "") or "").strip().upper()
    return ZoneInfo(_STATE_TIMEZONES.get(state, "Australia/Melbourne"))


def centre_today(db: Session, centre_id: str) -> date:
    return datetime.now(centre_timezone(db, centre_id)).date()
