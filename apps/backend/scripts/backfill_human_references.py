"""Backfill database-centre human references and record each new alias.

Run inside the backend container:

    python -m scripts.backfill_human_references

The command is idempotent. Existing current human references are reported but
are not audited again. It requires the database-centre setting created by the
legacy migration runner.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime

import sqlalchemy as sa
from sqlmodel import Session, text

from app.core.database import engine
from app.core.time import utc_now
from app.models.base import new_uuid
from app.services.identifiers import HumanReferenceEnsureRecord, ensure_human_references

AUDIT_ACTION = "identifier.human_ref.backfill"
AUDIT_ACTOR = "system"
AUDIT_REASON = "human references backfilled by maintenance command"


@dataclass(frozen=True)
class BackfillSummary:
    created: int
    existing: int


def _audit_table() -> sa.TableClause:
    columns = {
        "id": sa.String(),
        "created_by": sa.String(),
        "created_at": sa.DateTime(),
        "updated_by": sa.String(),
        "updated_at": sa.DateTime(),
        "entity_type": sa.String(),
        "entity_id": sa.String(),
        "centre_id": sa.String(),
        "action": sa.String(),
        "event_class": sa.String(),
        "source": sa.String(),
        "schema_version": sa.Integer(),
        "field": sa.String(),
        "old_value": sa.String(),
        "new_value": sa.String(),
        "reason": sa.String(),
        "redaction_policy": sa.String(),
    }
    return sa.table("audit_log", *(sa.column(name, kind) for name, kind in columns.items()))


def _centre_id(db: Session, record: HumanReferenceEnsureRecord) -> str | None:
    queries = {
        "sangat": "SELECT centre_id FROM sangat WHERE id = :entity_id",
        "family": "SELECT centre_id FROM family WHERE id = :entity_id",
        "sevadar": (
            "SELECT m.centre_id FROM sevadar s "
            "JOIN sangat m ON m.id = s.sangat_id WHERE s.id = :entity_id"
        ),
    }
    centre_query = queries.get(record.entity_type)
    if centre_query is None:
        raise ValueError(f"Unsupported human-reference entity type: {record.entity_type}")
    return db.execute(text(centre_query), {"entity_id": record.entity_uuid}).scalar_one_or_none()


def _record_created_alias(db: Session, record: HumanReferenceEnsureRecord, now: datetime) -> None:
    db.execute(
        sa.insert(_audit_table()).values(
            id=new_uuid(),
            created_by=AUDIT_ACTOR,
            created_at=now,
            updated_by=AUDIT_ACTOR,
            updated_at=now,
            entity_type=record.entity_type,
            entity_id=record.entity_uuid,
            centre_id=_centre_id(db, record),
            action=AUDIT_ACTION,
            event_class="SYSTEM_IMPORT",
            source="SYSTEM",
            schema_version=1,
            field="human_reference",
            old_value=None,
            new_value=json.dumps(record.external_id),
            reason=AUDIT_REASON,
            redaction_policy="default-v1",
        )
    )


def run_backfill(db: Session, *, writer_id: str = "identifier-backfill") -> BackfillSummary:
    records = ensure_human_references(db, writer_id=writer_id, created_by=AUDIT_ACTOR)
    now = utc_now()
    created = 0
    existing = 0
    for record in records:
        if record.created:
            _record_created_alias(db, record, now)
            created += 1
        else:
            existing += 1
    db.commit()
    return BackfillSummary(created=created, existing=existing)


def main() -> None:
    with Session(engine) as db:
        summary = run_backfill(db)
    print(f"created: {summary.created}")
    print(f"existing: {summary.existing}")


if __name__ == "__main__":
    main()
