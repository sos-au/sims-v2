"""Correct attendance centres and timestamps after the deployment-centre change."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import inspect, text
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session

from app.core.time import centre_timezone

_TIMESTAMP_COLUMNS = (
    "event_time",
    "event_end_time",
    "start_time",
    "end_time",
    "scheduled_time",
)


class CorrectAttendanceError(RuntimeError):
    """The attendance correction cannot safely run against this database."""


def _deployment_centre_id(db: Session) -> str:
    try:
        connection = db.connection()
        if not inspect(connection).has_table("database_centre"):
            raise CorrectAttendanceError("correct-attendance requires the database_centre table")
        rows = db.execute(text("SELECT centre_id FROM database_centre")).all()
    except CorrectAttendanceError:
        raise
    except SQLAlchemyError as exc:
        raise CorrectAttendanceError(f"cannot read database_centre: {exc}") from exc

    if len(rows) != 1:
        raise CorrectAttendanceError("correct-attendance requires exactly one database_centre row")
    centre_id = rows[0][0]
    if not centre_id:
        raise CorrectAttendanceError("database_centre row has no centre_id")
    return str(centre_id)


def _stored_utc(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        aware = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    else:
        aware = datetime.fromisoformat(str(value)).replace(tzinfo=UTC)
    return aware.astimezone(UTC).replace(tzinfo=None)


def _correct_timestamp(
    value: Any,
    *,
    wrong_timezone: ZoneInfo,
    right_timezone: ZoneInfo,
) -> datetime | None:
    stored = _stored_utc(value)
    if stored is None:
        return None
    local_wall_clock = stored.replace(tzinfo=UTC).astimezone(wrong_timezone)
    corrected = local_wall_clock.replace(
        tzinfo=right_timezone,
        fold=local_wall_clock.fold,
    )
    return corrected.astimezone(UTC).replace(tzinfo=None)


def _corrected_business_day(value: datetime | None, right_timezone: ZoneInfo) -> date | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC).astimezone(right_timezone).date()


def correct_attendance_rows(db: Session) -> int:
    """Correct attendance rows stored under a centre other than deployment."""
    deployment_centre_id = _deployment_centre_id(db)
    right_timezone = centre_timezone(db, deployment_centre_id)
    rows = (
        db.execute(
            text(
                """
            SELECT id, centre_id, event_time, event_end_time, start_time,
                   end_time, scheduled_time, manual_reason
            FROM sevadar_attendance
            WHERE centre_id <> :deployment_centre_id
            ORDER BY id
            """
            ),
            {"deployment_centre_id": deployment_centre_id},
        )
        .mappings()
        .all()
    )

    timezone_cache: dict[str, ZoneInfo] = {}
    for row in rows:
        wrong_centre_id = str(row["centre_id"])
        wrong_timezone = timezone_cache.setdefault(
            wrong_centre_id,
            centre_timezone(db, wrong_centre_id),
        )
        values = {
            column: _correct_timestamp(
                row[column],
                wrong_timezone=wrong_timezone,
                right_timezone=right_timezone,
            )
            for column in _TIMESTAMP_COLUMNS
        }
        event_time = values["event_time"]
        values["business_day"] = _corrected_business_day(event_time, right_timezone)
        reason = f"timezone corrected from {wrong_centre_id} to {deployment_centre_id}"
        previous_reason = row["manual_reason"]
        values["manual_reason"] = f"{previous_reason}; {reason}" if previous_reason else reason
        values["centre_id"] = deployment_centre_id
        values["id"] = row["id"]
        assignments = ", ".join(
            f"{column} = :{column}"
            for column in (*_TIMESTAMP_COLUMNS, "business_day", "manual_reason", "centre_id")
        )
        db.execute(
            text(f"UPDATE sevadar_attendance SET {assignments} WHERE id = :id"),
            values,
        )

    db.commit()
    return len(rows)
