"""Normalise attendance instants to the UTC authority columns.

Revision ID: 0053_utc_datetime_authority
Revises: 0052_seva_assignment_integrity
"""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from alembic import op
from sqlalchemy import text

revision = "0053_utc_datetime_authority"
down_revision = "0052_seva_assignment_integrity"
branch_labels = None
depends_on = None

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
_ATTENDANCE_UPDATE_BATCH_SIZE = 1000


def _timezone(value: str | None, state: str | None) -> ZoneInfo:
    return ZoneInfo(value or _STATE_TIMEZONES.get((state or "").upper(), "Australia/Melbourne"))


def _utc_from_local(value: datetime, timezone: ZoneInfo) -> datetime:
    if value.tzinfo is not None:
        return value.astimezone(UTC).replace(tzinfo=None)
    candidates: dict[datetime, datetime] = {}
    for fold in (0, 1):
        aware = value.replace(tzinfo=timezone, fold=fold)
        utc_value = aware.astimezone(UTC)
        if utc_value.astimezone(timezone).replace(tzinfo=None) == value:
            candidates[utc_value] = aware
    if len(candidates) != 1:
        raise RuntimeError(
            "Cannot normalise scheduled attendance time: "
            f"{value.isoformat()} is ambiguous or invalid in {timezone.key}"
        )
    return next(iter(candidates)).replace(tzinfo=None)


def _check_dialect(bind) -> None:
    if bind.dialect.name not in {"sqlite", "mysql"}:
        raise RuntimeError(f"UTC datetime migration is not implemented for {bind.dialect.name}")


def _normalise_attendance(bind) -> None:
    unresolved = int(
        bind.execute(
            text(
                "SELECT COUNT(*) FROM sevadar_attendance "
                "WHERE (start_time IS NOT NULL AND event_time IS NULL) "
                "OR (end_time IS NOT NULL AND event_end_time IS NULL)"
            )
        ).scalar_one()
    )
    if unresolved:
        raise RuntimeError(
            "Cannot normalise attendance instants: "
            f"{unresolved} row(s) lack authoritative UTC event times"
        )

    bind.execute(
        text("UPDATE sevadar_attendance SET start_time = event_time WHERE event_time IS NOT NULL")
    )
    bind.execute(
        text(
            "UPDATE sevadar_attendance SET end_time = event_end_time "
            "WHERE event_end_time IS NOT NULL"
        )
    )

    rows = bind.execute(
        text(
            "SELECT attendance.id, attendance.scheduled_time, centre.timezone, centre.state "
            "FROM sevadar_attendance AS attendance "
            "JOIN sevadar AS sevadar ON sevadar.id = attendance.sevadar_id "
            "JOIN sangat AS sangat ON sangat.id = sevadar.sangat_id "
            "JOIN centre AS centre ON centre.id = sangat.centre_id "
            "WHERE attendance.scheduled_time IS NOT NULL"
        )
    )
    update = text("UPDATE sevadar_attendance SET scheduled_time = :value WHERE id = :id")
    while batch := rows.fetchmany(_ATTENDANCE_UPDATE_BATCH_SIZE):
        updates = []
        for row in batch:
            value = datetime.fromisoformat(str(row.scheduled_time))
            utc_value = _utc_from_local(value, _timezone(row.timezone, row.state))
            updates.append({"id": row.id, "value": utc_value})
        if updates:
            bind.execute(update, updates)


def upgrade() -> None:
    bind = op.get_bind()
    _check_dialect(bind)
    _normalise_attendance(bind)


def downgrade() -> None:
    bind = op.get_bind()
    _check_dialect(bind)
    converted_rows = int(
        bind.execute(
            text(
                "SELECT COUNT(*) FROM sevadar_attendance "
                "WHERE scheduled_time IS NOT NULL OR start_time IS NOT NULL "
                "OR end_time IS NOT NULL OR event_time IS NOT NULL OR event_end_time IS NOT NULL"
            )
        ).scalar_one()
    )
    if converted_rows:
        raise RuntimeError(
            "Cannot downgrade UTC datetime authority while attendance instants exist"
        )
