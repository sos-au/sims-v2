"""Readable filter lines for the top of export files."""

import re
from collections.abc import Mapping
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlmodel import Session, select

from app.models.seva_area import EventType
from app.services.code_labels import FIELD_VALUE_LABELS, is_code_field, plain_code
from app.services.display_time import database_time_zone, export_date, export_datetime
from app.services.export_presentation import UNAVAILABLE

_LABELS = {
    "centres": "Centres",
    "selected_centre": "Centre",
    "centre_references": "Centres",
    "centre_reference": "Centre",
    "from": "From",
    "to": "To",
    "date_from": "From",
    "date_to": "To",
    "as_of": "As of",
    "snapshot_at": "Data as at",
    "sub_area": "Sub-area",
    "event_type_id": "Event type",
    "q": "Search",
    "is_available": "Available",
    "min_age": "Minimum age",
    "max_age": "Maximum age",
    "entity_type": "Record type",
    "entity_reference": "Record",
    "correlation_id": "Correlation reference",
    "limit": "Row limit",
    "row_count": "Rows in file",
    "limit_reached": "Row limit reached",
    "checksum_sha256": "Checksum (SHA-256)",
    "total_rows": "Total rows",
    "stream_expires_at": "Stream expires at",
}
_CODE_FILTER_KEYS = frozenset({"gender", "title", "role"})
_DATE_KEYS = frozenset({"from", "to", "date_from", "date_to", "as_of"})
_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _label(key: str) -> str:
    return _LABELS.get(key) or key.replace("_", " ").capitalize()


def _event_type_name(db: Session, event_type_id: str) -> str:
    value = db.exec(select(EventType.name).where(EventType.id == event_type_id)).first()
    return str(value) if value else UNAVAILABLE


def _date_text(value: str) -> str:
    try:
        return export_date(date.fromisoformat(value[:10]))
    except ValueError:
        return value


_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ISO_DATETIME = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}")


def _temporal_text(zone: ZoneInfo, value: Any) -> str | None:
    """Written text for any date or datetime value, or None for other values."""
    if isinstance(value, datetime):
        return export_datetime(value, zone)
    if isinstance(value, date):
        return export_date(value)
    if not isinstance(value, str):
        return None
    try:
        if _ISO_DATETIME.match(value):
            return export_datetime(datetime.fromisoformat(value), zone)
        if _ISO_DATE.match(value):
            return export_date(date.fromisoformat(value))
    except ValueError:
        return None
    return None


def looks_temporal(value: str) -> bool:
    return bool(_ISO_DATETIME.match(value) or _ISO_DATE.match(value))


def _selection_text(value: Mapping[str, Any]) -> str:
    return (
        f"{value.get('requested_count', 0)} requested, "
        f"{value.get('included_count', 0)} included, "
        f"{value.get('excluded_count', 0)} left out"
    )


def _scalar_text(db: Session, key: str, value: Any, value_labels: Mapping[str, str] | None) -> str:
    if isinstance(value, bool):
        return "Yes" if value else "No"
    temporal = _temporal_text(database_time_zone(db), value)
    if temporal is not None:
        return temporal
    if key in _DATE_KEYS and isinstance(value, str):
        return _date_text(value)
    if key == "event_type_id" and isinstance(value, str):
        return _event_type_name(db, value)
    if key == "weekday" and isinstance(value, int) and 1 <= value <= 7:
        return _WEEKDAYS[value - 1]
    if key == "quarter" and isinstance(value, int) and 1 <= value <= 4:
        return f"Q{value}"
    text_value = str(value)
    labelled = (value_labels or {}).get(text_value)
    if labelled is not None:
        return labelled
    if key in _CODE_FILTER_KEYS or is_code_field(key) or key in FIELD_VALUE_LABELS:
        return plain_code(key, text_value)
    return text_value


def _value_text(
    db: Session, key: str, value: Any, value_labels: Mapping[str, str] | None
) -> str | None:
    if value is None or value == "":
        return None
    if key == "selection" and isinstance(value, Mapping):
        return _selection_text(value)
    if isinstance(value, list):
        parts = [_scalar_text(db, key, item, value_labels) for item in value]
        return ", ".join(parts) if parts else "None"
    return _scalar_text(db, key, value, value_labels)


def _drop_repeated_centre(parts: list[str]) -> list[str]:
    """`Centres: X; Centre: X` says one thing twice; keep `Centre: X`."""
    singles = {part.removeprefix("Centre: ") for part in parts if part.startswith("Centre: ")}
    return [
        p
        for p in parts
        if not (p.startswith("Centres: ") and p.removeprefix("Centres: ") in singles)
    ]


def describe_filters(
    db: Session,
    scope: Mapping[str, Any],
    *,
    value_labels: Mapping[str, Mapping[str, str]] | None = None,
) -> list[str]:
    """Turn a frozen filter scope into `Label: value` parts, using names and written dates."""
    parts: list[str] = []
    for key, value in scope.items():
        text_value = _value_text(db, key, value, (value_labels or {}).get(key))
        if text_value is not None:
            parts.append(f"{_label(key)}: {text_value}")
    return _drop_repeated_centre(parts)


def filter_text(
    db: Session,
    scope: Mapping[str, Any],
    *,
    value_labels: Mapping[str, Mapping[str, str]] | None = None,
) -> str:
    """One line for the `# Filters` row of an export file."""
    return "; ".join(describe_filters(db, scope, value_labels=value_labels)) or "None"


_MAX_DEPTH = 3


def readable_value(value: Any, zone: ZoneInfo, *, depth: int = 0) -> str:
    """Plain text for a structured audit value: `Key: value; Key: value`, no Python syntax."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    temporal = _temporal_text(zone, value)
    if temporal is not None:
        return temporal
    if depth >= _MAX_DEPTH:
        return str(value)
    if isinstance(value, Mapping):
        parts = [
            f"{_label(str(key))}: {text_value}"
            for key, item in value.items()
            if (text_value := readable_value(item, zone, depth=depth + 1))
        ]
        return "; ".join(parts)
    if isinstance(value, list | tuple):
        return ", ".join(readable_value(item, zone, depth=depth + 1) for item in value)
    return str(value)
