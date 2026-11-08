"""Readable filter lines for the top of export files."""

from collections.abc import Mapping
from datetime import date, datetime
from typing import Any

from sqlmodel import Session, select

from app.models.id_card import IdCardStatus
from app.models.seva_area import EventType
from app.services.display_time import database_time_zone, export_date, export_datetime
from app.services.export_presentation import UNAVAILABLE

ID_CARD_STATUS_LABELS = {
    IdCardStatus.DRAFT.value: "Not printed",
    IdCardStatus.PRINTED.value: "Printed",
    IdCardStatus.ACTIVE.value: "Given to sevadar",
    IdCardStatus.DAMAGED.value: "Damaged",
    IdCardStatus.REVOKED.value: "Revoked",
    IdCardStatus.RETURNED.value: "Returned",
    IdCardStatus.DAMAGED_RETURNED.value: "Card damaged and returned",
    IdCardStatus.LOST.value: "Lost",
    IdCardStatus.REPLACED.value: "Replaced",
    IdCardStatus.CANCELLED.value: "Cancelled",
}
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
}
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


def _selection_text(value: Mapping[str, Any]) -> str:
    return (
        f"{value.get('requested_count', 0)} requested, "
        f"{value.get('included_count', 0)} included, "
        f"{value.get('excluded_count', 0)} left out"
    )


def _scalar_text(db: Session, key: str, value: Any, value_labels: Mapping[str, str] | None) -> str:
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if key == "snapshot_at" and isinstance(value, str):
        try:
            return export_datetime(datetime.fromisoformat(value), database_time_zone(db))
        except ValueError:
            return value
    if key in _DATE_KEYS and isinstance(value, str):
        return _date_text(value)
    if key == "event_type_id" and isinstance(value, str):
        return _event_type_name(db, value)
    if key == "weekday" and isinstance(value, int) and 1 <= value <= 7:
        return _WEEKDAYS[value - 1]
    text_value = str(value)
    return (value_labels or {}).get(text_value, text_value)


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
    return parts


def filter_text(
    db: Session,
    scope: Mapping[str, Any],
    *,
    value_labels: Mapping[str, Mapping[str, str]] | None = None,
) -> str:
    """One line for the `# Filters` row of an export file."""
    return "; ".join(describe_filters(db, scope, value_labels=value_labels)) or "None"
