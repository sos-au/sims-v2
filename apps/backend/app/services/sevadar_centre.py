"""Home vs operational centre resolution for sevadars (Plan 07 placement slice)."""

from __future__ import annotations

from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import text
from sqlmodel import Session

from app.core.time import utc_now


def sevadar_home_centre_id(db: Session, sevadar_id: str) -> str | None:
    row = db.execute(
        text(
            "SELECT m.centre_id FROM sevadar s JOIN sangat m ON m.id = s.sangat_id "
            "WHERE s.id = :sid"
        ),
        {"sid": sevadar_id},
    ).first()
    return row[0] if row else None


def has_active_placement(
    db: Session,
    *,
    sevadar_id: str,
    centre_id: str,
    now: datetime | None = None,
) -> bool:
    current = now or utc_now()
    row = db.execute(
        text(
            "SELECT 1 FROM sevadar_operational_placement "
            "WHERE sevadar_id = :sid AND centre_id = :cid AND status = 'ACTIVE' "
            "AND valid_from <= :now AND (valid_to IS NULL OR valid_to > :now) "
            "LIMIT 1"
        ),
        {"sid": sevadar_id, "cid": centre_id, "now": current},
    ).first()
    return row is not None


def sevadar_may_operate_at(
    db: Session,
    *,
    sevadar_id: str,
    centre_id: str,
    now: datetime | None = None,
) -> bool:
    home = sevadar_home_centre_id(db, sevadar_id)
    if home is None:
        return False
    if home == centre_id:
        return True
    return has_active_placement(db, sevadar_id=sevadar_id, centre_id=centre_id, now=now)


def assert_sevadar_may_operate_at(
    db: Session,
    *,
    sevadar_id: str,
    centre_id: str,
    now: datetime | None = None,
) -> str:
    """Return home centre id after verifying ops at ``centre_id`` is allowed."""
    home = sevadar_home_centre_id(db, sevadar_id)
    if home is None:
        raise HTTPException(status_code=404, detail="Sevadar not found")
    if not sevadar_may_operate_at(
        db, sevadar_id=sevadar_id, centre_id=centre_id, now=now
    ):
        raise HTTPException(
            status_code=403,
            detail="Sevadar has no home or active operational placement at this centre",
        )
    return home
