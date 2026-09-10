"""UUIDv7 identity defaults."""

from __future__ import annotations

import uuid
from datetime import date
from pathlib import Path

import pytest

from app.models.attendance import SevadarAttendance
from app.models.centre import Centre
from app.models.sangat_attendance import SangatAttendance

pytestmark = pytest.mark.unit

BACKEND_ROOT = Path(__file__).resolve().parents[2]
UUID4_PATTERNS = (
    "".join(("uuid.", "uuid", "4(")),
    "".join(("from uuid import ", "uuid4")),
    "".join(("uuid", "4()")),
)


def _is_uuid7(value: str) -> bool:
    return uuid.UUID(value).version == 7


def test_audit_base_defaults_to_uuidv7_for_new_models() -> None:
    centre = Centre(name="Melbourne", code="MEL")

    assert _is_uuid7(centre.id)


def test_attendance_models_inherit_uuidv7_primary_keys() -> None:
    sevadar_attendance = SevadarAttendance(
        sevadar_id=str(uuid.uuid7()),
        centre_id=str(uuid.uuid7()),
    )
    sangat_attendance = SangatAttendance(
        centre_id=str(uuid.uuid7()),
        event_id=str(uuid.uuid7()),
        attendance_date=date(2026, 7, 30),
    )

    assert _is_uuid7(sevadar_attendance.id)
    assert _is_uuid7(sangat_attendance.id)


def test_backend_sources_do_not_mint_uuid4_ids() -> None:
    offenders: list[str] = []
    for root in (BACKEND_ROOT / "app", BACKEND_ROOT / "scripts"):
        for path in root.rglob("*.py"):
            relative = path.relative_to(BACKEND_ROOT).as_posix()
            if relative == "app/server_backup.py" or relative.startswith("app/legacy_migration/"):
                # Backup and migration staging IDs are not operational model IDs.
                continue
            text = path.read_text(encoding="utf-8")
            if any(pattern in text for pattern in UUID4_PATTERNS):
                offenders.append(relative)

    assert offenders == []
