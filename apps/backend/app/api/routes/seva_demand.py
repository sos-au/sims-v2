"""Seva demand endpoints — planned headcount CRUD (Decision 029 / Plan 25 Package 1)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    allowed_centre_ids_for_permission,
    assert_centre_access,
)
from app.models.seva_demand import (
    SevaDemandCreate,
    SevaDemandListFilters,
    SevaDemandRead,
    SevaDemandUpdate,
)
from app.services import seva_demand as seva_demand_service

router = APIRouter(prefix="/seva-demand", tags=["seva-demand"])


def _require_any_permission(access: CurrentAccess, permission: str) -> None:
    if permission not in access.all_permissions:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Requires permission: {permission}",
        )


@router.get(
    "",
    response_model=list[SevaDemandRead],
)
def list_seva_demand(
    *,
    db: SessionDep,
    access: CurrentAccess,
    filters: Annotated[SevaDemandListFilters, Depends()],
) -> list[SevaDemandRead]:
    scoped = allowed_centre_ids_for_permission(access, "seva_demand.read", filters.centre_id)
    allowed = None if scoped is None else set(scoped)
    try:
        return seva_demand_service.list_seva_demand(
            db,
            allowed_centres=allowed,
            event_id=filters.event_id,
            limit=filters.limit,
            offset=filters.offset,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.get(
    "/{demand_id}",
    response_model=SevaDemandRead,
)
def get_seva_demand(
    *,
    db: SessionDep,
    access: CurrentAccess,
    demand_id: str,
) -> SevaDemandRead:
    _require_any_permission(access, "seva_demand.read")
    demand, event = seva_demand_service.get_seva_demand(db, demand_id)
    assert_centre_access(access, event.centre_id)
    if "seva_demand.read" not in access.permissions_for(event.centre_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Requires permission: seva_demand.read",
        )
    return seva_demand_service.to_read(db, demand, event.centre_id)


@router.post(
    "",
    response_model=SevaDemandRead,
    status_code=status.HTTP_201_CREATED,
)
def create_seva_demand(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    body: SevaDemandCreate,
) -> SevaDemandRead:
    _require_any_permission(access, "seva_demand.write")
    event = seva_demand_service.require_event(db, body.event_id, check_active=False)
    assert_centre_access(access, event.centre_id)
    if "seva_demand.write" not in access.permissions_for(event.centre_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Requires permission: seva_demand.write",
        )
    return seva_demand_service.create_seva_demand(db, body, actor_id=current_user.id)


@router.patch(
    "/{demand_id}",
    response_model=SevaDemandRead,
)
def update_seva_demand(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    demand_id: str,
    body: SevaDemandUpdate,
) -> SevaDemandRead:
    _require_any_permission(access, "seva_demand.write")
    _demand, event = seva_demand_service.get_seva_demand(db, demand_id)
    assert_centre_access(access, event.centre_id)
    if "seva_demand.write" not in access.permissions_for(event.centre_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Requires permission: seva_demand.write",
        )
    return seva_demand_service.update_seva_demand(db, demand_id, body, actor_id=current_user.id)


@router.delete(
    "/{demand_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def soft_delete_seva_demand(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    demand_id: str,
) -> None:
    _require_any_permission(access, "seva_demand.write")
    _demand, event = seva_demand_service.get_seva_demand(db, demand_id)
    assert_centre_access(access, event.centre_id)
    if "seva_demand.write" not in access.permissions_for(event.centre_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Requires permission: seva_demand.write",
        )
    seva_demand_service.soft_delete_seva_demand(db, demand_id, actor_id=current_user.id)
