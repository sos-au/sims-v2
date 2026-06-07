"""SevaArea endpoints.

GET /seva-areas  — return the full tree (depth=0 categories with nested children)

Query parameters:
  ?category={name}         filter tree to a single depth-0 subtree by name
  ?event_type={code}       filter to areas belonging to an event_type by code
  ?depth=0                 return only depth-0 category nodes (no children)
  ?flat=true               return flat list of all matching nodes (no nesting)
"""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlmodel import select

from app.api.deps import CurrentUser, SessionDep, require_permission
from app.models.seva_area import EventType, SevaArea, SevaAreaRead

router = APIRouter(prefix="/seva-areas", tags=["seva-areas"])


@router.get(
    "",
    response_model=list[SevaAreaRead],
    dependencies=[Depends(require_permission("sevadar.read"))],
)
def list_seva_areas(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    category: str | None = Query(default=None, description="Filter to this category name (depth-0)"),
    event_type: str | None = Query(default=None, description="Filter by event_type code"),
    depth: int | None = Query(default=None, description="Return only nodes at this depth (0=categories)"),
    flat: bool = Query(default=False, description="Return flat list instead of nested tree"),
) -> list[SevaAreaRead]:
    """Return the seva area tree.

    By default returns depth-0 categories with their full nested children
    (selectin-loaded via the relationship).  Use ?flat=true for a flat list,
    ?depth=0 for categories only, or ?category=Satsang to restrict to one subtree.
    """
    stmt = select(SevaArea).where(SevaArea.is_active == True)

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
    root_stmt = select(SevaArea).where(SevaArea.depth == 0, SevaArea.is_active == True)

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
