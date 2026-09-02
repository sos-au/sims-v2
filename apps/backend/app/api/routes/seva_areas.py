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
from app.models.seva_area import (
    EventType,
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


@router.get(
    "/event-types",
    response_model=list[EventTypeOption],
    dependencies=[Depends(require_permission("sevadar.read"))],
)
def list_event_types(*, db: SessionDep, current_user: CurrentUser) -> list[EventTypeOption]:
    del current_user
    rows = db.exec(select(EventType).where(EventType.is_active == True)).all()  # noqa: E712
    return [EventTypeOption(id=row.id, code=row.code, name=row.name) for row in rows]


def _owner_filter(db: SessionDep, access: CurrentAccess, centre_id: str | None) -> list[str] | None:
    if centre_id is not None:
        allowed_centre_ids_for_permission(access, "sevadar.read", centre_id)
        return [resolve_catalogue_centre(db, centre_id)]
    if access.is_national:
        return None
    allowed = allowed_centre_ids_for_permission(access, "sevadar.read")
    owners: list[str] = []
    for allowed_id in allowed or []:
        owner_id = resolve_catalogue_centre(db, allowed_id)
        if owner_id not in owners:
            owners.append(owner_id)
    return owners


def _read_area(node: SevaArea, children: list[SevaAreaRead]) -> SevaAreaRead:
    return SevaAreaRead(
        id=node.id,
        parent_centre_id=node.parent_centre_id,
        parent_id=node.parent_id,
        event_type_id=node.event_type_id,
        name=node.name,
        code=node.code,
        depth=node.depth,
        sort_order=node.sort_order,
        is_active=node.is_active,
        children=children,
    )


def _area_tree(rows: list[SevaArea]) -> list[SevaAreaRead]:
    by_parent: dict[str | None, list[SevaArea]] = {}
    for row in rows:
        by_parent.setdefault(row.parent_id, []).append(row)
    for siblings in by_parent.values():
        siblings.sort(key=lambda row: (row.sort_order, row.name, row.id))

    def build(node: SevaArea) -> SevaAreaRead:
        return _read_area(node, [build(child) for child in by_parent.get(node.id, [])])

    return [build(root) for root in by_parent.get(None, [])]


def _descendants(db: SessionDep, node_id: str) -> list[SevaArea]:
    result: list[SevaArea] = []
    pending = [node_id]
    seen = {node_id}
    while pending:
        parent_id = pending.pop()
        children = db.exec(select(SevaArea).where(SevaArea.parent_id == parent_id)).all()
        for child in children:
            if child.id in seen:
                raise HTTPException(status_code=409, detail="Seva area hierarchy contains a cycle")
            seen.add(child.id)
            result.append(child)
            pending.append(child.id)
    return result


def _assert_area_scope(db: SessionDep, access: CurrentAccess, node: SevaArea) -> str:
    owner_id = resolve_catalogue_centre(db, node.parent_centre_id)
    assert_centre_permission(access, "seva_area.manage", owner_id)
    return owner_id


def _reorder_area(
    db: SessionDep,
    current_user: CurrentUser,
    node: SevaArea,
    owner_id: str,
    direction: str,
) -> SevaAreaRead:
    siblings = db.exec(
        select(SevaArea).where(
            SevaArea.parent_centre_id == owner_id,
            SevaArea.parent_id == node.parent_id,
            SevaArea.event_type_id == node.event_type_id,
        )
    ).all()
    siblings.sort(key=lambda row: (row.sort_order, row.name, row.id))
    index = next(index for index, sibling in enumerate(siblings) if sibling.id == node.id)
    target_index = index - 1 if direction == "up" else index + 1
    if target_index < 0 or target_index >= len(siblings):
        return _read_area(node, [])

    before_order = node.sort_order
    for position, sibling in enumerate(siblings):
        sibling.sort_order = position
        sibling.updated_by = current_user.id
        db.add(sibling)
    siblings[index].sort_order = target_index
    siblings[target_index].sort_order = index
    audit_service.record_field_changes(
        db,
        entity_type="seva_area",
        entity_id=node.id,
        actor_id=current_user.id,
        centre_id=owner_id,
        before={"sort_order": before_order},
        after={"sort_order": node.sort_order},
        action="seva_area.update",
    )
    db.commit()
    db.refresh(node)
    return _read_area(node, [])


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
    if event_type is not None:
        event_type_row = db.exec(select(EventType).where(EventType.code == event_type)).first()
        if event_type_row is None:
            raise HTTPException(status_code=404, detail="Event type not found")
        stmt = stmt.where(SevaArea.event_type_id == event_type_row.id)
    if depth is not None:
        stmt = stmt.where(SevaArea.depth == depth)
        rows = db.exec(stmt.order_by(SevaArea.sort_order, SevaArea.name)).all()
        return [_read_area(row, []) for row in rows]

    rows = db.exec(stmt.order_by(SevaArea.sort_order, SevaArea.name, SevaArea.id)).all()
    tree = _area_tree(rows)
    if category is not None:
        tree = [node for node in tree if node.name == category]
    if flat:
        return [
            node
            for root in tree
            for node in [
                root,
                *root.children,
                *(grandchild for child in root.children for grandchild in child.children),
            ]
        ]
    return tree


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
            raise HTTPException(
                status_code=400, detail="event_type_id is required for a new category"
            )
        event_type = db.get(EventType, body.event_type_id)
        if event_type is None:
            raise HTTPException(status_code=404, detail="Event type not found")
        if not event_type.is_active:
            raise HTTPException(status_code=422, detail="Event type is inactive")
        event_type_id = body.event_type_id
        depth = 0
        code = generate_seva_area_code(db, body.name, None, owner_id)
    siblings = db.exec(
        select(SevaArea).where(
            SevaArea.parent_centre_id == owner_id,
            SevaArea.parent_id == body.parent_id,
            SevaArea.event_type_id == event_type_id,
        )
    ).all()
    sort_order = (
        body.sort_order
        if body.sort_order is not None
        else max((sibling.sort_order for sibling in siblings), default=-1) + 1
    )
    node = SevaArea(
        parent_centre_id=owner_id,
        parent_id=body.parent_id,
        event_type_id=event_type_id,
        name=body.name.strip(),
        code=code,
        depth=depth,
        sort_order=sort_order,
        created_by=current_user.id,
    )
    db.add(node)
    db.flush()
    if depth == 1:
        ensure_default_leaf_for_area(db, node, actor_id=current_user.id)
    audit_service.record_registered(
        db,
        action="seva_area.create",
        entity_type="seva_area",
        entity_id=node.id,
        actor_id=current_user.id,
        centre_id=owner_id,
        field="code",
        new_value=node.code,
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
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    area_id: str,
    body: SevaAreaUpdate,
) -> SevaAreaRead:
    node = db.get(SevaArea, area_id)
    if node is None:
        raise HTTPException(status_code=404, detail="Seva area not found")
    owner_id = _assert_area_scope(db, access, node)
    updates = body.model_dump(exclude_unset=True)
    reorder = updates.pop("reorder", None)
    if reorder is not None:
        if updates:
            raise HTTPException(status_code=422, detail="Reorder cannot include other updates")
        return _reorder_area(db, current_user, node, owner_id, reorder)
    descendants = _descendants(db, node.id)
    descendant_ids = {descendant.id for descendant in descendants}
    new_parent_id = updates.get("parent_id", node.parent_id)
    if new_parent_id == node.id or new_parent_id in descendant_ids:
        raise HTTPException(status_code=422, detail="A node cannot be parented under itself")
    new_parent = db.get(SevaArea, new_parent_id) if new_parent_id else None
    if new_parent_id and (new_parent is None or new_parent.parent_centre_id != owner_id):
        raise HTTPException(status_code=422, detail="Parent must be in the same catalogue")
    if new_parent is not None and new_parent.event_type_id != node.event_type_id:
        raise HTTPException(status_code=422, detail="Parent must use the same event type")
    new_depth = (new_parent.depth + 1) if new_parent else 0
    by_parent: dict[str, list[SevaArea]] = {}
    for descendant in descendants:
        by_parent.setdefault(descendant.parent_id or "", []).append(descendant)
    subtree_depths: dict[str, int] = {node.id: new_depth}
    pending = [node.id]
    while pending:
        parent_id = pending.pop()
        for child in by_parent.get(parent_id, []):
            subtree_depths[child.id] = subtree_depths[parent_id] + 1
            pending.append(child.id)
    if any(depth > MAX_DEPTH for depth in subtree_depths.values()):
        raise HTTPException(status_code=422, detail="Cannot reparent beyond the supported depth")
    if updates.get("is_active") is False and any(child.is_active for child in descendants):
        raise HTTPException(status_code=409, detail="Deactivate active descendants first")
    before = {
        "name": node.name,
        "is_active": node.is_active,
        "parent_id": node.parent_id,
        "sort_order": node.sort_order,
    }
    for field, value in updates.items():
        setattr(node, field, value)
    for descendant in descendants:
        descendant.depth = subtree_depths[descendant.id]
        descendant.updated_by = current_user.id
        db.add(descendant)
    node.depth = new_depth
    node.updated_by = current_user.id
    db.add(node)
    audit_service.record_field_changes(
        db,
        entity_type="seva_area",
        entity_id=node.id,
        actor_id=current_user.id,
        centre_id=owner_id,
        before=before,
        after={
            "name": node.name,
            "is_active": node.is_active,
            "parent_id": node.parent_id,
            "sort_order": node.sort_order,
        },
        action="seva_area.update",
    )
    db.commit()
    db.refresh(node)
    return _read_area(node, [])
