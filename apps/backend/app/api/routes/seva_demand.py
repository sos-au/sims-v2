"""Seva demand endpoints — planned headcount CRUD (Decision 028 / Plan 24 Package 1)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    allowed_centre_ids,
    assert_centre_access,
    require_permission,
)
from app.models.seva_demand import SevaDemandCreate, SevaDemandRead, SevaDemandUpdate
from app.services import seva_demand as seva_demand_service

router = APIRouter(prefix="/seva-demand", tags=["seva-demand"])


@router.get(
    "",
    response_model=list[SevaDemandRead],
    dependencies=[Depends(require_permission("seva_demand.read"))],
)
def list_seva_demand(
    *,
    db: SessionDep,
    access: CurrentAccess,
    centre_id: str | None = Query(default=None),
    event_id: str | None = Query(default=None),
) -> list[SevaDemandRead]:
    scoped = allowed_centre_ids(access, centre_id)
    allowed = None if scoped is None else set(scoped)
    return seva_demand_service.list_seva_demand(db, allowed_centres=allowed, event_id=event_id)


@router.get(
    "/{demand_id}",
    response_model=SevaDemandRead,
    dependencies=[Depends(require_permission("seva_demand.read"))],
)
def get_seva_demand(
    *,
    db: SessionDep,
    access: CurrentAccess,
    demand_id: str,
) -> SevaDemandRead:
    demand, event = seva_demand_service.get_seva_demand(db, demand_id)
    assert_centre_access(access, event.centre_id)
    return seva_demand_service.to_read(demand, event.centre_id)


@router.post(
    "",
    response_model=SevaDemandRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("seva_demand.write"))],
)
def create_seva_demand(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    body: SevaDemandCreate,
) -> SevaDemandRead:
    event = seva_demand_service.require_event(db, body.event_id)
    assert_centre_access(access, event.centre_id)
    return seva_demand_service.create_seva_demand(db, body, actor_id=current_user.id)


@router.patch(
    "/{demand_id}",
    response_model=SevaDemandRead,
    dependencies=[Depends(require_permission("seva_demand.write"))],
)
def update_seva_demand(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    demand_id: str,
    body: SevaDemandUpdate,
) -> SevaDemandRead:
    _demand, event = seva_demand_service.get_seva_demand(db, demand_id)
    assert_centre_access(access, event.centre_id)
    return seva_demand_service.update_seva_demand(
        db, demand_id, body, actor_id=current_user.id
    )


@router.delete(
    "/{demand_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_permission("seva_demand.write"))],
)
def soft_delete_seva_demand(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    demand_id: str,
) -> None:
    _demand, event = seva_demand_service.get_seva_demand(db, demand_id)
    assert_centre_access(access, event.centre_id)
    seva_demand_service.soft_delete_seva_demand(db, demand_id, actor_id=current_user.id)
