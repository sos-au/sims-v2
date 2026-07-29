"""UUIDv7 identity defaults."""

from __future__ import annotations

import uuid
from datetime import date

import pytest

from app.models.attendance import SevadarAttendance
from app.models.centre import Centre
from app.models.sangat_attendance import SangatAttendance

pytestmark = pytest.mark.unit


def _is_uuid7(value: str) -> bool:
    return uuid.UUID(value).version == 7


def test_audit_base_defaults_to_uuidv7_for_new_models() -> None:
    centre = Centre(name="Melbourne", code="MEL")

    assert _is_uuid7(centre.id)


def test_attendance_models_inherit_uuidv7_primary_keys() -> None:
    sevadar_attendance = SevadarAttendance(sevadar_id=str(uuid.uuid7()))
    sangat_attendance = SangatAttendance(
        event_id=str(uuid.uuid7()),
        attendance_date=date(2026, 7, 30),
    )

    assert _is_uuid7(sevadar_attendance.id)
    assert _is_uuid7(sangat_attendance.id)
