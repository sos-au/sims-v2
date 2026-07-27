"""Backfill sevadar.legacy_sevadar_id by decoding the migrated qr_code.

Every qr_code migrated from the legacy system base64-encodes
"{legacy_numeric_id}:{timestamp}" (confirmed: all 2383 rows with a qr_code
decode cleanly). Extracting that id into its own column means it survives QR
regeneration going forward (which overwrites qr_code with an opaque token).

Idempotent: only fills rows where legacy_sevadar_id IS NULL. Run in the app
container:
  docker exec sims-backend-app-1 python -m scripts.backfill_legacy_sevadar_id
"""
import base64

from sqlmodel import Session, text

from app.core.database import engine


def _decode_legacy_id(qr: str) -> int | None:
    try:
        dec = base64.b64decode(qr).decode("utf-8")
        return int(dec.split(":")[0])
    except Exception:
        return None


with Session(engine) as s:
    rows = s.execute(
        text(
            "SELECT id, qr_code FROM sevadar "
            "WHERE qr_code IS NOT NULL AND legacy_sevadar_id IS NULL"
        )
    ).all()

    updates = []
    skipped = 0
    for r in rows:
        legacy_id = _decode_legacy_id(r.qr_code)
        if legacy_id is None:
            skipped += 1
            continue
        updates.append({"id": r.id, "legacy_id": legacy_id})

    for u in updates:
        s.execute(
            text("UPDATE sevadar SET legacy_sevadar_id = :legacy_id WHERE id = :id"), u
        )
    s.commit()

print(f"backfilled: {len(updates)}")
print(f"skipped (undecodable qr_code): {skipped}")
