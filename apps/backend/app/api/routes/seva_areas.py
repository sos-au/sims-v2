"""Parent-centre-scoped Seva Area catalogue endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlmodel import SQLModel, select

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    allowed_centre_ids_for_permission,
    assert_centre_permission,
    require_permission,
)
from app.models.centre import CentreHierarchyRole
from app.models.seva_area import (
    EventType,
    EventTypeRead,
    SevaArea,
    SevaAreaCreate,
    SevaAreaRead,
    SevaAreaUpdate,
)
from app.services import audit_service
from app.services.catalogue_scope import resolve_catalogue_centre
from app.services.seva_area_taxonomy import ensure_default_leaf_for_area, generate_seva_area_code

router = APIRouter(prefix="/seva-areas", tags=["seva-areas"])
MAX_DEPTH = 2


class EventTypeOption(SQLModel):
    id: str
    code: str
    name: str


class EventTypeCreate(SQLModel):
    code: str
    name: str


class EventTypeUpdate(SQLModel):
    code: str | None = None
    name: str | None = None
    is_active: bool | None = None


def _owner_filter(
    db: SessionDep, access: CurrentAccess, centre_id: str | None
) -> list[str] | None:
    if centre_id is not None:
        owner_id = resolve_catalogue_centre(db, centre_id)
        allowed_centre_ids_for_permission(access, "seva_area.manage", owner_id)
        return [owner_id]
    if access.is_national:
        return None
    return allowed_centre_ids_for_permission(access, "seva_area.manage")


def _assert_area_scope(db: SessionDep, access: CurrentAccess, area: SevaArea) -> str:
    owner_id = area.parent_centre_id
    assert_centre_permission(access, "seva_area.manage", owner_id)
    return owner_id


@router.get(
    "/event-types",
    response_model=list[EventTypeOption],
    dependencies=[Depends(require_permission("sevadar.read"))],
)
def list_event_types(*, db: SessionDep, current_user: CurrentUser) -> list[EventTypeOption]:
    del current_user
    rows = db.exec(select(EventType).where(EventType.is_active == True)).all()  # noqa: E712
    return [EventTypeOption(id=r.id, code=r.code, name=r.name) for r in rows]


@router.get(
    "",
    response_model=list[SevaAreaRead],
    dependencies=[Depends(require_permission("sevadar.read"))],
)
def list_seva_areas(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    centre_id: str | None = Query(default=None),
    category: str | None = Query(default=None),
    event_type: str | None = Query(default=None),
    depth: int | None = Query(default=None),
    flat: bool = Query(default=False),
    include_inactive: bool = Query(default=False),
) -> list[SevaAreaRead]:
    del current_user
    owners = _owner_filter(db, access, centre_id)
    stmt = select(SevaArea)
    if owners is not None:
        if not owners:
            return []
        stmt = stmt.where(SevaArea.parent_centre_id.in_(owners))
    if not include_inactive:
        stmt = stmt.where(SevaArea.is_active == True)  # noqa: E712
    if depth is not None:
        stmt = stmt.where(SevaArea.depth == depth)
        if event_type is not None:
            event_type_row = db.exec(select(EventType).where(EventType.code == event_type)).first()
            if event_type_row is None:
                raise HTTPException(status_code=404, detail="Event type not found")
            stmt = stmt.where(SevaArea.event_type_id == event_type_row.id)
        rows = db.exec(stmt.order_by(SevaArea.sort_order, SevaArea.name)).all()
        return [SevaAreaRead.model_validate(r, from_attributes=True) for r in rows]

    root_stmt = stmt.where(SevaArea.depth == 0)
    if event_type is not None:
        event_type_row = db.exec(select(EventType).where(EventType.code == event_type)).first()
        if event_type_row is None:
            raise HTTPException(status_code=404, detail="Event type not found")
        root_stmt = root_stmt.where(SevaArea.event_type_id == event_type_row.id)
    if category is not None:
        root_stmt = root_stmt.where(SevaArea.name == category)
    roots = db.exec(root_stmt.order_by(SevaArea.sort_order, SevaArea.name)).all()
    if flat:
        return [
            SevaAreaRead.model_validate(node, from_attributes=True)
            for root in roots
            for node in [root, *root.children, *(grandchild for child in root.children for grandchild in child.children)]
        ]
    return [SevaAreaRead.model_validate(root, from_attributes=True) for root in roots]


@router.post(
    "",
    response_model=SevaAreaRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("seva_area.manage"))],
)
def create_seva_area(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, body: SevaAreaCreate
) -> SevaAreaRead:
    owner_id = body.parent_centre_id
    if owner_id is None:
        raise HTTPException(status_code=422, detail="parent_centre_id is required")
    owner_id = resolve_catalogue_centre(db, owner_id)
    allowed_centre_ids_for_permission(access, "seva_area.manage", owner_id)
    parent = db.get(SevaArea, body.parent_id) if body.parent_id else None
    if body.parent_id and (parent is None or parent.parent_centre_id != owner_id):
        raise HTTPException(status_code=404, detail="Parent node not found")
    if parent is not None:
        if parent.depth >= MAX_DEPTH:
            raise HTTPException(status_code=400, detail="Cannot add a child under a sub-area")
        event_type_id = parent.event_type_id
        depth = parent.depth + 1
        code = generate_seva_area_code(db, body.name, parent.code, owner_id)
    else:
        if not body.event_type_id:
            raise HTTPException(status_code=400, detail="event_type_id is required for a new category")
        if db.get(EventType, body.event_type_id) is None:
            raise HTTPException(status_code=404, detail="Event type not found")
        event_type_id = body.event_type_id
        depth = 0
        code = generate_seva_area_code(db, body.name, None, owner_id)
    node = SevaArea(
        parent_centre_id=owner_id,
        parent_id=body.parent_id,
        event_type_id=event_type_id,
        name=body.name.strip(),
        code=code,
        depth=depth,
        sort_order=body.sort_order if body.sort_order is not None else 0,
        created_by=current_user.id,
    )
    db.add(node)
    db.flush()
    if depth == 1:
        ensure_default_leaf_for_area(db, node, actor_id=current_user.id)
    audit_service.record_registered(
        db, action="seva_area.create", entity_type="seva_area", entity_id=node.id,
        actor_id=current_user.id, centre_id=owner_id, field="code", new_value=node.code,
    )
    db.commit()
    db.refresh(node)
    return SevaAreaRead.model_validate(node, from_attributes=True)


@router.patch(
    "/{area_id}",
    response_model=SevaAreaRead,
    dependencies=[Depends(require_permission("seva_area.manage"))],
)
def update_seva_area(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, area_id: str, body: SevaAreaUpdate
) -> SevaAreaRead:
    node = db.get(SevaArea, area_id)
    if node is None:
        raise HTTPException(status_code=404, detail="Seva area not found")
    owner_id = _assert_area_scope(db, access, node)
    updates = body.model_dump(exclude_unset=True)
    new_parent_id = updates.get("parent_id", node.parent_id)
    new_parent = db.get(SevaArea, new_parent_id) if new_parent_id else None
    if new_parent_id and (new_parent is None or new_parent.parent_centre_id != owner_id):
        raise HTTPException(status_code=422, detail="Parent must be in the same catalogue")
    new_depth = (new_parent.depth + 1) if new_parent else 0
    if new_depth > MAX_DEPTH:
        raise HTTPException(status_code=422, detail="Cannot reparent beyond the supported depth")
    if new_parent is not None and new_parent.event_type_id != node.event_type_id:
        raise HTTPException(status_code=422, detail="Parent must use the same event type")
    descendants = db.exec(select(SevaArea).where(SevaArea.parent_id == node.id)).all()
    if updates.get("is_active") is False and any(child.is_active for child in descendants):
        raise HTTPException(status_code=409, detail="Deactivate active descendants first")
    before = {"name": node.name, "is_active": node.is_active, "parent_id": node.parent_id, "sort_order": node.sort_order}
    for field, value in updates.items():
        setattr(node, field, value)
    node.depth = new_depth
    node.updated_by = current_user.id
    db.add(node)
    audit_service.record_field_changes(
        db, entity_type="seva_area", entity_id=node.id, actor_id=current_user.id, centre_id=owner_id,
        before=before, after={"name": node.name, "is_active": node.is_active, "parent_id": node.parent_id, "sort_order": node.sort_order},
        action="seva_area.update",
    )
    db.commit()
    db.refresh(node)
    return SevaAreaRead.model_validate(node, from_attributes=True)
