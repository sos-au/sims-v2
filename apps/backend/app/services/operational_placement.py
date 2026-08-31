"""Sevadar operational placement create / list / end."""

from __future__ import annotations

from datetime import datetime

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlmodel import Session, select

from app.core.time import utc_now
from app.models.centre import Centre
from app.models.operational_placement import (
    PlacementCreate,
    PlacementListResponse,
    PlacementRecord,
    PlacementStatus,
    SevadarOperationalPlacement,
)
from app.models.sevadar import Sevadar, SevadarProfileKind, SevadarStatus
from app.services import audit_service
from app.services.sevadar_centre import sevadar_home_centre_id


def _to_record(db: Session, row: SevadarOperationalPlacement) -> PlacementRecord:
    centre = db.get(Centre, row.centre_id)
    return PlacementRecord(
        id=row.id,
        sevadar_id=row.sevadar_id,
        centre_id=row.centre_id,
        centre_name=centre.name if centre else None,
        status=PlacementStatus(row.status),
        valid_from=row.valid_from,
        valid_to=row.valid_to,
        reason=row.reason,
    )


def list_placements(db: Session, sevadar_id: str) -> PlacementListResponse:
    rows = db.exec(
        select(SevadarOperationalPlacement)
        .where(SevadarOperationalPlacement.sevadar_id == sevadar_id)
        .order_by(SevadarOperationalPlacement.valid_from.desc())
    ).all()
    return PlacementListResponse(items=[_to_record(db, row) for row in rows])


def create_placement(
    db: Session,
    *,
    sevadar_id: str,
    body: PlacementCreate,
    actor_id: str,
) -> PlacementRecord:
    sevadar = db.get(Sevadar, sevadar_id)
    if sevadar is None or sevadar.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    if sevadar.status != SevadarStatus.ACTIVE:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Sevadar is not active")
    if sevadar.profile_kind == SevadarProfileKind.HOSTED_GUEST.value:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "Hosted guest profiles cannot receive operational placements; "
                "create placements from the home-centre profile only"
            ),
        )

    home = sevadar_home_centre_id(db, sevadar_id)
    if home is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    if body.centre_id == home:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Placement centre must differ from the sevadar's home centre",
        )
    if db.get(Centre, body.centre_id) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="centre_id not found"
        )

    now = utc_now()
    valid_from = body.valid_from or now
    if valid_from.tzinfo is not None:
        valid_from = valid_from.replace(tzinfo=None)

    existing = db.execute(
        text(
            "SELECT id FROM sevadar_operational_placement "
            "WHERE sevadar_id = :sid AND centre_id = :cid AND status = 'ACTIVE' LIMIT 1"
        ),
        {"sid": sevadar_id, "cid": body.centre_id},
    ).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An active placement already exists for this centre",
        )

    row = SevadarOperationalPlacement(
        sevadar_id=sevadar_id,
        centre_id=body.centre_id,
        status=PlacementStatus.ACTIVE.value,
        valid_from=valid_from,
        valid_to=None,
        reason=body.reason,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(row)
    db.flush()
    audit_service.record_registered(
        db,
        action="sevadar.placement.create",
        entity_type="sevadar_operational_placement",
        entity_id=row.id,
        actor_id=actor_id,
        centre_id=home,
        field="centre_id",
        old_value=None,
        new_value=body.centre_id,
        reason=body.reason,
    )
    db.commit()
    db.refresh(row)
    return _to_record(db, row)


def end_placement(
    db: Session,
    *,
    sevadar_id: str,
    placement_id: str,
    actor_id: str,
    ended_at: datetime | None = None,
) -> PlacementRecord:
    row = db.get(SevadarOperationalPlacement, placement_id)
    if row is None or row.sevadar_id != sevadar_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Placement not found")
    if row.status != PlacementStatus.ACTIVE.value:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Placement is not active")

    now = ended_at or utc_now()
    if now.tzinfo is not None:
        now = now.replace(tzinfo=None)
    row.status = PlacementStatus.ENDED.value
    row.valid_to = now
    row.updated_by = actor_id
    db.add(row)
    audit_service.record_registered(
        db,
        action="sevadar.placement.end",
        entity_type="sevadar_operational_placement",
        entity_id=row.id,
        actor_id=actor_id,
        centre_id=sevadar_home_centre_id(db, sevadar_id) or row.centre_id,
        field="status",
        old_value=PlacementStatus.ACTIVE.value,
        new_value=PlacementStatus.ENDED.value,
    )
    db.commit()
    db.refresh(row)
    return _to_record(db, row)
