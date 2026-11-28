"""Human references for migrated sevadars, sangat members and families."""

from __future__ import annotations

from collections import Counter

from sqlmodel import Session

from app.legacy_migration.context import MigrationContext
from app.legacy_migration.types import RunStatus, StageResult
from app.services.identifiers import ENTITY_PREFIXES, ensure_human_references

_STAGE = "references"
_WRITER_ID = "legacy-migration"
_ACTOR = "initial_migration"
_FIRST_SANGAT_FAMILY_SEQUENCE = 1000
# One lease covers every row of one entity type, so it must outlast the largest centre.
_LEASE_SECONDS = 600


def migrate_references(context: MigrationContext) -> StageResult:
    """Give every sevadar, sangat member and family its reference in the database centre."""
    session: Session = context.target_session
    try:
        with session.begin():
            records = ensure_human_references(
                session,
                writer_id=_WRITER_ID,
                created_by=_ACTOR,
                lease_seconds=_LEASE_SECONDS,
                first_sangat_family_sequence=_FIRST_SANGAT_FAMILY_SEQUENCE,
            )
    except Exception as error:
        session.rollback()
        return StageResult(_STAGE, RunStatus.FAILED, error=str(error) or type(error).__name__)
    given = Counter(record.entity_type for record in records if record.created)
    counts = tuple((entity_type, given[entity_type]) for entity_type in ENTITY_PREFIXES)
    return StageResult(_STAGE, RunStatus.SUCCEEDED, sum(given.values()), counts=counts)


__all__ = ["migrate_references"]
