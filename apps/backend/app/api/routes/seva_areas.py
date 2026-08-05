"""SevaArea endpoints.

GET   /seva-areas             — return the full tree (depth=0 categories with nested children)
GET   /seva-areas/event-types — list event types, for the new-category picker
POST  /seva-areas              — create a category/area/sub-area node (admin only)
PATCH /seva-areas/{id}         — rename/deactivate a node (admin only)

Query parameters (GET):
  ?category={name}         filter tree to a single depth-0 subtree by name
  ?event_type={code}       filter to areas belonging to an event_type by code
  ?depth=0                 return only depth-0 category nodes (no children)
  ?flat=true               return flat list of all matching nodes (no nesting)
  ?include_inactive=true   include inactive nodes (for the admin management page)

Seva areas are a shared, org-wide taxonomy (Property, Satsang, Spiritual, …)
used identically across every centre — unlike document/certificate types,
this catalog is NOT centre-scoped, so write access is gated behind
`seva_area.manage` (NATIONAL_ADMIN only, see role_enum.py).
"""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlmodel import SQLModel, select

from app.api.deps import CurrentUser, SessionDep, require_permission
from app.models.seva_area import (
    EventType,
    SevaArea,
    SevaAreaCreate,
    SevaAreaRead,
    SevaAreaUpdate,
)
from app.services import audit_service
from app.services.seva_area_taxonomy import (
    ensure_default_leaf_for_area,
    generate_seva_area_code,
)

router = APIRouter(prefix="/seva-areas", tags=["seva-areas"])

MAX_DEPTH = 2  # 0=category, 1=area, 2=sub-area (leaf)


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
    """All event types, for the new-category picker."""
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
    category: str | None = Query(
        default=None, description="Filter to this category name (depth-0)"
    ),
    event_type: str | None = Query(default=None, description="Filter by event_type code"),
    depth: int | None = Query(
        default=None, description="Return only nodes at this depth (0=categories)"
    ),
    flat: bool = Query(default=False, description="Return flat list instead of nested tree"),
    include_inactive: bool = Query(default=False, description="Include inactive nodes"),
) -> list[SevaAreaRead]:
    """Return the seva area tree.

    By default returns depth-0 categories with their full nested children
    (selectin-loaded via the relationship).  Use ?flat=true for a flat list,
    ?depth=0 for categories only, or ?category=Satsang to restrict to one subtree.
    """
    stmt = select(SevaArea)
    if not include_inactive:
        stmt = stmt.where(SevaArea.is_active == True)  # noqa: E712

    # If depth filter is requested, return flat list at that depth
    if depth is not None:
        stmt = stmt.where(SevaArea.depth == depth)
        if event_type is not None:
            et = db.exec(select(EventType).where(EventType.code == event_type)).first()
            if et is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"EventType with code '{event_type}' not found",
                )
            stmt = stmt.where(SevaArea.event_type_id == et.id)
        rows = db.exec(stmt.order_by(SevaArea.name)).all()
        return [SevaAreaRead.model_validate(r, from_attributes=True) for r in rows]

    # Build the tree from depth-0 roots
    root_stmt = select(SevaArea).where(SevaArea.depth == 0)
    if not include_inactive:
        root_stmt = root_stmt.where(SevaArea.is_active == True)  # noqa: E712

    if event_type is not None:
        et = db.exec(select(EventType).where(EventType.code == event_type)).first()
        if et is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"EventType with code '{event_type}' not found",
            )
        root_stmt = root_stmt.where(SevaArea.event_type_id == et.id)

    if category is not None:
        root_stmt = root_stmt.where(SevaArea.name == category)

    roots = db.exec(root_stmt.order_by(SevaArea.name)).all()

    if flat:
        # Return flat list: roots + all descendants
        all_nodes: list[SevaArea] = []
        for root in roots:
            all_nodes.append(root)
            # depth-1 children (selectin-loaded)
            for child in root.children:
                all_nodes.append(child)
                for grandchild in child.children:
                    all_nodes.append(grandchild)
        return [SevaAreaRead.model_validate(n, from_attributes=True) for n in all_nodes]

    # Return nested tree (children already selectin-loaded from model relationship)
    return [SevaAreaRead.model_validate(r, from_attributes=True) for r in roots]


def _generate_code(db, name: str, prefix: str | None) -> str:
    return generate_seva_area_code(db, name, prefix)


@router.post(
    "",
    response_model=SevaAreaRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("seva_area.manage"))],
)
def create_seva_area(
    *, db: SessionDep, current_user: CurrentUser, body: SevaAreaCreate
) -> SevaAreaRead:
    if body.parent_id:
        parent = db.get(SevaArea, body.parent_id)
        if parent is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Parent node not found"
            )
        if parent.depth >= MAX_DEPTH:
            raise HTTPException(
                status_code=400, detail="Cannot add a child under a sub-area (max depth reached)"
            )
        event_type_id = parent.event_type_id
        depth = parent.depth + 1
        code = _generate_code(db, body.name, parent.code)
    else:
        if not body.event_type_id:
            raise HTTPException(
                status_code=400, detail="event_type_id is required for a new top-level category"
            )
        et = db.get(EventType, body.event_type_id)
        if et is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Event type not found"
            )
        event_type_id = et.id
        depth = 0
        code = _generate_code(db, body.name, et.code)

    node = SevaArea(
        parent_id=body.parent_id,
        event_type_id=event_type_id,
        name=body.name,
        code=code,
        depth=depth,
        created_by=current_user.id,
    )
    db.add(node)
    db.flush()
    # Decision 030: depth-1 area gets a same-named assignable leaf when empty.
    if depth == 1:
        ensure_default_leaf_for_area(db, node, actor_id=current_user.id)
    audit_service.record_registered(
        db,
        action="seva_area.create",
        entity_type="seva_area",
        entity_id=node.id,
        actor_id=current_user.id,
        centre_id=None,
        field="code",
        old_value=None,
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
    *, db: SessionDep, current_user: CurrentUser, area_id: str, body: SevaAreaUpdate
) -> SevaAreaRead:
    node = db.get(SevaArea, area_id)
    if node is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Seva area not found")
    before = {"name": node.name, "is_active": node.is_active}
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(node, field, value)
    node.updated_by = current_user.id
    db.add(node)
    after = {"name": node.name, "is_active": node.is_active}
    audit_service.record_field_changes(
        db,
        entity_type="seva_area",
        entity_id=node.id,
        actor_id=current_user.id,
        centre_id=None,
        before=before,
        after=after,
        action="seva_area.update",
    )
    db.commit()
    db.refresh(node)
    return SevaAreaRead.model_validate(node, from_attributes=True)
