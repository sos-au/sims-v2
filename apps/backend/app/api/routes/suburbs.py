"""Suburb reference data and global suburb administration."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Field, SQLModel, select

from app.api.deps import CurrentUser, SessionDep, require_permission
from app.models.centre import AustralianState
from app.models.suburb import Suburb
from app.services import audit_service

router = APIRouter(prefix="/suburbs", tags=["suburbs"])


class SuburbOption(SQLModel):
    name: str
    postcode: str | None = None
    state: str


class SuburbManageOption(SuburbOption):
    id: str


class SuburbCreate(SQLModel):
    name: str = Field(min_length=1, max_length=100)
    state: AustralianState
    postcode: str | None = Field(default=None, max_length=4)


class SuburbUpdate(SQLModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    postcode: str | None = Field(default=None, max_length=4)


def _clean_name(value: str) -> str:
    name = value.strip()
    if not name:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Suburb name must contain text.",
        )
    return name


def _clean_postcode(value: str | None) -> str | None:
    return value.strip() or None if value is not None else None


@router.get(
    "",
    response_model=list[SuburbOption],
    dependencies=[Depends(require_permission("sangat.read"))],
)
def list_suburbs(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    state: str | None = Query(default=None, description="Filter to a state, e.g. VIC"),
) -> list[SuburbOption]:
    del current_user
    stmt = select(Suburb)
    if state is not None:
        stmt = stmt.where(Suburb.state == state)
    rows = db.exec(stmt.order_by(Suburb.name)).all()
    return [
        SuburbOption(name=row.name, postcode=row.postcode, state=row.state.value) for row in rows
    ]


@router.get(
    "/manage",
    response_model=list[SuburbManageOption],
    dependencies=[Depends(require_permission("suburb.manage"))],
)
def manage_suburbs(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    state: AustralianState | None = Query(default=None, description="Filter to a state, e.g. VIC"),
) -> list[SuburbManageOption]:
    del current_user
    stmt = select(Suburb)
    if state is not None:
        stmt = stmt.where(Suburb.state == state)
    rows = db.exec(stmt.order_by(Suburb.name)).all()
    return [
        SuburbManageOption(
            id=row.id,
            name=row.name,
            postcode=row.postcode,
            state=row.state.value,
        )
        for row in rows
    ]


@router.post(
    "",
    response_model=SuburbManageOption,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("suburb.manage"))],
)
def create_suburb(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    body: SuburbCreate,
) -> SuburbManageOption:
    name = _clean_name(body.name)
    existing = db.exec(
        select(Suburb).where(
            func.lower(Suburb.name) == name.lower(),
            Suburb.state == body.state,
        )
    ).first()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A suburb with this name already exists in the selected state.",
        )
    postcode = _clean_postcode(body.postcode)
    suburb = Suburb(
        name=name,
        state=body.state,
        postcode=postcode,
        created_by=current_user.id,
        updated_by=current_user.id,
    )
    db.add(suburb)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A suburb with this name already exists in the selected state.",
        ) from exc
    audit_service.record_registered(
        db,
        action="suburb.create",
        entity_type="suburb",
        entity_id=suburb.id,
        actor_id=current_user.id,
        field="catalogue",
        old_value=None,
        new_value={"name": suburb.name, "state": suburb.state.value, "postcode": suburb.postcode},
    )
    db.commit()
    db.refresh(suburb)
    return SuburbManageOption(
        id=suburb.id,
        name=suburb.name,
        postcode=suburb.postcode,
        state=suburb.state.value,
    )


@router.patch(
    "/{suburb_id}",
    response_model=SuburbManageOption,
    dependencies=[Depends(require_permission("suburb.manage"))],
)
def update_suburb(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    suburb_id: str,
    body: SuburbUpdate,
) -> SuburbManageOption:
    suburb = db.get(Suburb, suburb_id)
    if suburb is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Suburb not found")
    before = {"name": suburb.name, "state": suburb.state.value, "postcode": suburb.postcode}
    updates = body.model_dump(exclude_unset=True)
    if "name" in updates:
        suburb.name = _clean_name(updates["name"])
    if "postcode" in updates:
        suburb.postcode = _clean_postcode(updates["postcode"])
    conflict = db.exec(
        select(Suburb).where(
            func.lower(Suburb.name) == suburb.name.lower(),
            Suburb.state == suburb.state,
            Suburb.id != suburb.id,
        )
    ).first()
    if conflict is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A suburb with this name already exists in the selected state.",
        )
    suburb.updated_by = current_user.id
    db.add(suburb)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A suburb with this name already exists in the selected state.",
        ) from exc
    audit_service.record_registered(
        db,
        action="suburb.update",
        entity_type="suburb",
        entity_id=suburb.id,
        actor_id=current_user.id,
        field="catalogue",
        old_value=before,
        new_value={"name": suburb.name, "state": suburb.state.value, "postcode": suburb.postcode},
    )
    db.commit()
    db.refresh(suburb)
    return SuburbManageOption(
        id=suburb.id,
        name=suburb.name,
        postcode=suburb.postcode,
        state=suburb.state.value,
    )


@router.delete(
    "/{suburb_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_permission("suburb.manage"))],
)
def delete_suburb(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    suburb_id: str,
) -> None:
    suburb = db.get(Suburb, suburb_id)
    if suburb is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Suburb not found")
    in_use = db.execute(
        text(
            "SELECT 1 FROM family "
            "WHERE LOWER(TRIM(COALESCE(suburb, ''))) = LOWER(TRIM(:name)) "
            "AND state = :state LIMIT 1"
        ),
        {"name": suburb.name, "state": suburb.state.value},
    ).first()
    if in_use:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This suburb is in use by a family and cannot be deleted.",
        )
    audit_service.record_registered(
        db,
        action="suburb.delete",
        entity_type="suburb",
        entity_id=suburb.id,
        actor_id=current_user.id,
        field="catalogue",
        old_value={"name": suburb.name, "state": suburb.state.value, "postcode": suburb.postcode},
        new_value=None,
    )
    db.delete(suburb)
    db.commit()
