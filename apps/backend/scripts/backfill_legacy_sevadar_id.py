"""Backfill sevadar.legacy_sevadar_id from preserved identifier aliases.

The identifier migration preserves the legacy numeric value as a string alias.
Extracting that id into its own column means it survives QR credential changes.

Idempotent: only fills rows where legacy_sevadar_id IS NULL. Run in the app
container:
  docker exec sims-backend-app-1 python -m scripts.backfill_legacy_sevadar_id
"""

from sqlmodel import Session, text

from app.core.database import engine


def _legacy_id(value: str) -> int | None:
    try:
        return int(value)
    except ValueError:
        return None


with Session(engine) as s:
    rows = s.execute(
        text(
            "SELECT alias.entity_uuid AS id, alias.external_id "
            "FROM external_identifier_alias AS alias "
            "JOIN sevadar ON sevadar.id = alias.entity_uuid "
            "WHERE alias.entity_type = 'sevadar' "
            "AND alias.identifier_type = 'LEGACY' "
            "AND alias.source_system = 'legacy_django' "
            "AND alias.namespace = 'sevadar' "
            "AND sevadar.legacy_sevadar_id IS NULL"
        )
    ).all()

    legacy_ids_by_sevadar: dict[str, int] = {}
    skipped = 0
    for r in rows:
        legacy_id = _legacy_id(r.external_id)
        if legacy_id is None:
            skipped += 1
            continue
        existing = legacy_ids_by_sevadar.get(r.id)
        if existing is not None and existing != legacy_id:
            raise RuntimeError(f"Conflicting legacy sevadar IDs for {r.id}")
        legacy_ids_by_sevadar[r.id] = legacy_id

    updates = [
        {"id": sevadar_id, "legacy_id": legacy_id}
        for sevadar_id, legacy_id in legacy_ids_by_sevadar.items()
    ]

    for u in updates:
        s.execute(text("UPDATE sevadar SET legacy_sevadar_id = :legacy_id WHERE id = :id"), u)
    s.commit()

print(f"backfilled: {len(updates)}")
print(f"skipped (non-numeric legacy alias): {skipped}")
