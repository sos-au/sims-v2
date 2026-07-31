"""Time helpers for current naive-UTC schema."""

from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import text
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


def utc_now_naive() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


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
