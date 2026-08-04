"""Plan 24 retirement guard for sevadar weekday availability.

Operational reads/writes are denied. After ``RETIREMENT_ACTIVE``, Alembic
``0056_drop_sevadar_availability`` removes the table; archive revision
``0002_sevadar_availability`` remains labelled historical evidence.
"""

from __future__ import annotations

from typing import Any

AVAILABILITY_RETIRED_DETAIL = "Sevadar weekday availability is retired (Decision 028 / Plan 24)."

ARCHIVE_IMPORT_DENY_WRITERS = (
    "scripts/migrate_availability.py",
    "scripts/migrate_legacy.py",
    "app.fixtures.seed_demo_data",
    "POST/PATCH /api/v1/sevadars (availability field)",
)


def reject_retired_availability_payload(data: Any) -> Any:
    """Fail closed when a request body still carries the retired field."""
    if isinstance(data, dict) and "availability" in data:
        raise ValueError(AVAILABILITY_RETIRED_DETAIL)
    return data


def deny_availability_import(*, writer: str) -> None:
    """Refuse legacy/fixture/script writers that would recreate availability rows."""
    raise RuntimeError(
        f"{writer}: sevadar availability import/write is denied "
        "(Decision 028 / Plan 24 Package 2 runtime guard)."
    )


def assert_archive_import_denied(*, writer: str) -> None:
    """AV-01 archive import-deny probe — same fail-closed gate as migrate writers."""
    deny_availability_import(writer=writer)
