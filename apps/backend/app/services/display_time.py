"""Human-readable dates and times in the database centre's time zone."""

import logging
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from sqlmodel import Session

from app.core.time import centre_timezone
from app.models.centre import Centre
from app.services.identifiers import DatabaseCentreNotConfigured, database_centre_id

logger = logging.getLogger(__name__)

# Fixed table: strftime %b and %p follow the process locale.
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_LONG_MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
_UTC_ZONE = ZoneInfo("UTC")
_missing_warned = False


def database_time_zone(db: Session) -> ZoneInfo:
    """Return the database centre's zone, or UTC when no database centre exists."""
    try:
        centre = db.get(Centre, database_centre_id(db))
    except DatabaseCentreNotConfigured:
        centre = None
    if centre is None:
        _warn_missing_once()
        return _UTC_ZONE
    if centre.timezone:
        return ZoneInfo(centre.timezone)
    return centre_timezone(db, centre.id)


def _warn_missing_once() -> None:
    global _missing_warned
    if _missing_warned:
        return
    _missing_warned = True
    logger.warning("Display time: the database centre is missing; using UTC")


def database_today(db: Session) -> date:
    """Today in the database centre's zone."""
    return datetime.now(database_time_zone(db)).date()


def _date_text(value: date) -> str:
    return f"{value.day:02d} {_MONTHS[value.month - 1]} {value.year}"


def _calendar_date(value: date) -> date:
    if isinstance(value, datetime):
        raise TypeError("A calendar date is required; convert an instant with its zone first")
    return value


def _clock_text(local: datetime) -> str:
    hour = local.hour % 12 or 12
    meridiem = "am" if local.hour < 12 else "pm"
    return f"{hour:02d}:{local.minute:02d} {meridiem}"


def _local(value: datetime, zone: ZoneInfo) -> datetime:
    aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value
    return aware.astimezone(zone)


def display_date(value: date) -> str:
    """Screen and PDF text for a calendar date: `12 Oct 2026`. Never shifts it by a zone."""
    return _date_text(_calendar_date(value))


def display_date_long(value: date) -> str:
    """Long text for a calendar date in a document: `2 August 2026`."""
    day = _calendar_date(value)
    return f"{day.day} {_LONG_MONTHS[day.month - 1]} {day.year}"


def display_datetime(value: datetime, zone: ZoneInfo) -> str:
    """Screen and PDF text for an instant: `12 Oct 2026, 02:14 pm`. Naive means UTC."""
    local = _local(value, zone)
    return f"{_date_text(local)}, {_clock_text(local)}"


# Every CSV cell and export header line formats dates through these two
# functions, so the final export format changes here only.
def export_date(value: date) -> str:
    """File text for a calendar date: `12 Oct 2026`."""
    return _date_text(_calendar_date(value))


def export_datetime(value: datetime, zone: ZoneInfo) -> str:
    """File text for an instant: `12 Oct 2026 02:14 pm`. Naive means UTC."""
    local = _local(value, zone)
    return f"{_date_text(local)} {_clock_text(local)}"


def export_month(bucket: str) -> str:
    """File text for a `YYYY-MM` month bucket: `Oct 2026`."""
    year, month = bucket.split("-")
    return f"{_MONTHS[int(month) - 1]} {year}"


def export_datetime_or_blank(value: datetime | str | None, zone: ZoneInfo) -> str:
    """Export an instant that may arrive as ISO text from raw SQL; empty when unset."""
    if value is None or value == "":
        return ""
    parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
    return export_datetime(parsed, zone)


def export_date_or_blank(value: date | datetime | str | None) -> str:
    """Export a calendar date that may arrive as ISO text from raw SQL; empty when unset."""
    if value is None or value == "":
        return ""
    if isinstance(value, str):
        return export_date(date.fromisoformat(value[:10]))
    if isinstance(value, datetime):
        return export_date(value.date())  # a date column read back as a datetime
    return export_date(value)


def export_generated(db: Session, generated_at: datetime) -> str:
    """Text for an export's `# Generated` line, in the database centre's zone."""
    return export_datetime(generated_at, database_time_zone(db))


def file_stamp(db: Session, at: datetime) -> str:
    """Sortable local stamp for file names, e.g. `2026-10-12_1414`."""
    return _local(at, database_time_zone(db)).strftime("%Y-%m-%d_%H%M")
