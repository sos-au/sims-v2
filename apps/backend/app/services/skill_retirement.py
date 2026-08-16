"""Retirement guard for sevadar skills.

Skills are no longer part of SIMS operational data. Historical migration
evidence may mention them, but no runtime writer may recreate skill rows.
"""

from __future__ import annotations

from typing import Any

SKILLS_RETIRED_DETAIL = "Sevadar skills are retired and are not supported by SIMS."

ARCHIVE_IMPORT_DENY_WRITERS = (
    "scripts/migrate_skills_certs.py",
    "app.fixtures.seed_reference_data",
    "POST/PATCH /api/v1/sevadars (skill_ids field)",
)


def reject_retired_skill_payload(data: Any) -> Any:
    """Fail closed when a request body still carries retired skill fields."""
    if isinstance(data, dict) and {"skill_ids", "skills"}.intersection(data):
        raise ValueError(SKILLS_RETIRED_DETAIL)
    return data


def deny_skill_import(*, writer: str) -> None:
    """Refuse legacy, fixture or script writers that would recreate skill rows."""
    raise RuntimeError(
        f"{writer}: sevadar skill import/write is denied "
        "(retired schema; no skill data is migrated)."
    )


def assert_archive_import_denied(*, writer: str) -> None:
    """Probe the same fail-closed gate used by retired import writers."""
    deny_skill_import(writer=writer)
