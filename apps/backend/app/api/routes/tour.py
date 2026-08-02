"""Master Tour cycle lifecycle endpoints."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    allowed_centre_ids,
    assert_centre_access,
    require_permission,
)
from app.core.time import utc_now_naive
from app.models.centre import Centre
from app.models.tour import (
    TourCycle,
    TourCycleAction,
    TourCycleCreate,
    TourCycleRead,
    TourCycleStatus,
    TourCycleTransitionRequest,
)
from app.services import audit_service
from app.services.audit_contract import AuditEvent

router = APIRouter(prefix="/tour", tags=["tour"])


def _api_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _read(cycle: TourCycle) -> TourCycleRead:
    return TourCycleRead(
        id=cycle.id,
        centre_id=cycle.centre_id,
        name=cycle.name,
        cycle_year=cycle.cycle_year,
        eoi_open_at=_api_utc(cycle.eoi_open_at),
        eoi_close_at=_api_utc(cycle.eoi_close_at),
        attendance_cutoff_at=_api_utc(cycle.attendance_cutoff_at),
        status=cycle.status,
        notes=cycle.notes,
    )


def _assert_tour_permission(access: CurrentAccess, centre_id: str, permission: str) -> None:
    assert_centre_access(access, centre_id)
    if permission not in access.permissions_for(centre_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Requires {permission} for this centre",
        )


def _get_cycle(
    db, cycle_id: str, access: CurrentAccess, permission: str = "tour.read"
) -> TourCycle:
    cycle = db.get(TourCycle, cycle_id)
    if cycle is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tour cycle not found")
    _assert_tour_permission(access, cycle.centre_id, permission)
    return cycle


@router.post(
    "/cycles",
    response_model=TourCycleRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("tour.manage"))],
)
def create_cycle(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, body: TourCycleCreate
) -> TourCycleRead:
    _assert_tour_permission(access, body.centre_id, "tour.manage")
    if db.get(Centre, body.centre_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Centre not found")
    existing = db.exec(
        select(TourCycle).where(
            TourCycle.centre_id == body.centre_id,
            TourCycle.cycle_year == body.cycle_year,
        )
    ).first()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A Tour cycle already exists for this centre and year",
        )
    cycle = TourCycle(
        **body.model_dump(),
        status=TourCycleStatus.DRAFT,
        created_by=current_user.id,
        updated_by=current_user.id,
    )
    db.add(cycle)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A Tour cycle already exists for this centre and year",
        ) from exc
    db.refresh(cycle)
    return _read(cycle)


@router.get(
    "/cycles",
    response_model=list[TourCycleRead],
    dependencies=[Depends(require_permission("tour.read"))],
)
def list_cycles(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    centre_id: str | None = Query(default=None),
) -> list[TourCycleRead]:
    if centre_id is not None and "tour.read" not in access.permissions_for(centre_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Requires tour.read for this centre",
        )
    scoped_ids = allowed_centre_ids(access, centre_id)
    if scoped_ids is not None and not scoped_ids:
        return []
    if scoped_ids is not None:
        scoped_ids = [cid for cid in scoped_ids if "tour.read" in access.permissions_for(cid)]
        if not scoped_ids:
            return []
    statement = select(TourCycle).order_by(TourCycle.cycle_year.desc(), TourCycle.name)
    if scoped_ids is not None:
        statement = statement.where(TourCycle.centre_id.in_(scoped_ids))
    return [_read(cycle) for cycle in db.exec(statement).all()]


@router.get(
    "/cycles/{cycle_id}",
    response_model=TourCycleRead,
    dependencies=[Depends(require_permission("tour.read"))],
)
def get_cycle(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, cycle_id: str
) -> TourCycleRead:
    return _read(_get_cycle(db, cycle_id, access))


@router.post(
    "/cycles/{cycle_id}/transition",
    response_model=TourCycleRead,
    dependencies=[Depends(require_permission("tour.manage"))],
)
def transition_cycle(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    cycle_id: str,
    body: TourCycleTransitionRequest,
) -> TourCycleRead:
    cycle = _get_cycle(db, cycle_id, access, "tour.manage")
    if body.action != TourCycleAction.OPEN or cycle.status != TourCycleStatus.DRAFT:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot apply {body.action.value} to cycle in {cycle.status.value} state",
        )
    previous_status = cycle.status
    next_status = TourCycleStatus.OPEN
    result = db.execute(
        update(TourCycle)
        .where(TourCycle.id == cycle.id, TourCycle.status == previous_status)
        .values(status=next_status, updated_at=utc_now_naive(), updated_by=current_user.id)
    )
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Tour cycle changed; retry"
        )
    audit_service.record_event(
        db,
        AuditEvent(
            entity_type="tour_cycle",
            entity_id=cycle.id,
            action="transition",
            actor_id=current_user.id,
            centre_id=cycle.centre_id,
            field="status",
            old_value=previous_status,
            new_value=next_status,
            reason=body.reason,
        ),
    )
    db.commit()
    db.refresh(cycle)
    return _read(cycle)
