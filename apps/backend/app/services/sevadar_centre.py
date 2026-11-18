"""Home vs operational centre resolution for sevadars (Plan 07 placement slice)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import bindparam, text
from sqlmodel import Session

from app.core.time import utc_now
from app.services.auth import EffectiveAccess

PLACEMENT_CHUNK = 500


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
    if not sevadar_may_operate_at(db, sevadar_id=sevadar_id, centre_id=centre_id, now=now):
        raise HTTPException(
            status_code=422,
            detail="Sevadar has no home or active operational placement at this centre",
        )
    return home


def _active_placement_centres(
    db: Session, sevadar_ids: list[str], now: datetime
) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    statement = text(
        "SELECT sevadar_id, centre_id FROM sevadar_operational_placement "
        "WHERE sevadar_id IN :sids AND status = 'ACTIVE' "
        "AND valid_from <= :now AND (valid_to IS NULL OR valid_to > :now)"
    ).bindparams(bindparam("sids", expanding=True))
    for start in range(0, len(sevadar_ids), PLACEMENT_CHUNK):
        chunk = sevadar_ids[start : start + PLACEMENT_CHUNK]
        for sevadar_id, centre_id in db.execute(statement, {"sids": chunk, "now": now}):
            found.setdefault(sevadar_id, []).append(centre_id)
    return found


def _holds_qr(access: EffectiveAccess, centre_id: str) -> bool:
    return access.can_access_centre(centre_id) and "attendance.qr" in access.permissions_for(
        centre_id
    )


def qr_photo_sevadar_ids(
    db: Session, access: EffectiveAccess, home_centres: Mapping[str, str]
) -> frozenset[str]:
    """QR check-in confirms identity by photo, at the home centre or a placement centre."""
    if not home_centres:
        return frozenset()
    placements = _active_placement_centres(db, list(home_centres), utc_now())
    return frozenset(
        sevadar_id
        for sevadar_id, home in home_centres.items()
        if any(_holds_qr(access, centre) for centre in [home, *placements.get(sevadar_id, [])])
    )


def photo_viewable_sevadar_ids(
    db: Session, access: EffectiveAccess, home_centres: Mapping[str, str]
) -> frozenset[str]:
    """Sevadars whose headshot the file route serves to this user (``home_centres``: id to home)."""
    readers = {
        sevadar_id
        for sevadar_id, home in home_centres.items()
        if access.can_access_centre(home) and "sevadar.read" in access.permissions_for(home)
    }
    rest = {key: home for key, home in home_centres.items() if key not in readers}
    return frozenset(readers) | qr_photo_sevadar_ids(db, access, rest)
