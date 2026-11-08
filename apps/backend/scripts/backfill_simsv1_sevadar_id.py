"""Backfill SIMS v1 Sevadar identifiers from preserved aliases.

The identifier migration preserves the v1 numeric value as a string alias.
Extracting that value into its own column means it survives QR credential
changes. Card IDs are not touched here; they come from the canonical card ID path.

Idempotent: only fills missing values. Run in the app container:
  docker exec sims-backend-app-1 python -m scripts.backfill_simsv1_sevadar_id
"""

from sqlmodel import Session, text

from app.core.database import engine


def _simsv1_id(value: str) -> int | None:
    try:
        return int(value)
    except ValueError:
        return None


with Session(engine) as session:
    rows = session.execute(
        text(
            "SELECT alias.entity_uuid AS id, alias.external_id, c.state, "
            "sevadar.simsv1_sevadar_id "
            "FROM external_identifier_alias AS alias "
            "JOIN sevadar ON sevadar.id = alias.entity_uuid "
            "JOIN sangat ON sangat.id = sevadar.sangat_id "
            "JOIN centre c ON c.id = sangat.centre_id "
            "WHERE alias.entity_type = 'sevadar' "
            "AND alias.identifier_type = 'LEGACY' "
            "AND alias.source_system IN ('legacy_django', 'legacy_import') "
            "AND alias.namespace = 'sevadar' "
            "AND sevadar.simsv1_sevadar_id IS NULL"
        )
    ).all()

    values_by_sevadar: dict[str, int] = {}
    skipped = 0
    for row in rows:
        parsed_id = _simsv1_id(row.external_id)
        if parsed_id is None:
            skipped += 1
            continue
        existing = values_by_sevadar.get(row.id)
        if existing is not None and existing != parsed_id:
            raise RuntimeError(f"Conflicting SIMS v1 Sevadar IDs for {row.id}")
        values_by_sevadar[row.id] = parsed_id

    updates = [
        {"id": sevadar_id, "simsv1_sevadar_id": simsv1_id}
        for sevadar_id, simsv1_id in values_by_sevadar.items()
    ]

    for update in updates:
        session.execute(
            text(
                "UPDATE sevadar SET "
                "simsv1_sevadar_id = COALESCE(simsv1_sevadar_id, :simsv1_sevadar_id) "
                "WHERE id = :id"
            ),
            update,
        )
    session.commit()

print(f"backfilled: {len(updates)}")
print(f"skipped (non-numeric SIMS v1 alias): {skipped}")
