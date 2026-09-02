"""Centre catalogue ownership, topology validation and cloning."""

from __future__ import annotations

from fastapi import HTTPException, status
from sqlmodel import Session, select

from app.models.centre import Centre, CentreClassification, CentreHierarchyRole
from app.models.seva_area import SevaArea


def resolve_catalogue_centre(db: Session, centre_id: str) -> str:
    """Return the parent catalogue id for a Satellite, or its own id."""
    centre = db.get(Centre, centre_id)
    if centre is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Centre not found")
    if centre.hierarchy_role == CentreHierarchyRole.SATELLITE:
        if centre.parent_centre_id is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Satellite centre has no parent catalogue.",
            )
        return centre.parent_centre_id
    return centre.id


def validate_centre_topology(
    db: Session,
    classification: CentreClassification,
    hierarchy_role: CentreHierarchyRole | None,
    parent_centre_id: str | None,
    *,
    centre_id: str | None = None,
    is_active: bool = True,
) -> None:
    """Validate centre classification and parent type without changing data."""
    if classification == CentreClassification.CONSTRUCTION_SITE:
        if hierarchy_role is not None or parent_centre_id is not None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Construction sites must not have a hierarchy role or parent centre.",
            )
        if (
            centre_id is not None
            and db.exec(select(Centre).where(Centre.parent_centre_id == centre_id)).first()
            is not None
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot change a parent centre while satellite centres exist.",
            )
        return
    if hierarchy_role is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Satsang centres require a hierarchy role.",
        )
    if hierarchy_role == CentreHierarchyRole.PARENT:
        if parent_centre_id is not None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Parent centres must not have a parent centre.",
            )
        return
    if centre_id is not None and parent_centre_id == centre_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A centre must not be its own parent.",
        )
    if (
        centre_id is not None
        and db.exec(select(Centre).where(Centre.parent_centre_id == centre_id)).first() is not None
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot change a parent centre to a satellite while satellite centres exist.",
        )
    if parent_centre_id is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Satellite centres require an active parent centre.",
        )
    parent = db.get(Centre, parent_centre_id)
    if parent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Parent centre not found")
    if parent.classification != CentreClassification.SATSANG or (
        parent.hierarchy_role != CentreHierarchyRole.PARENT
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A satellite parent must be a Satsang parent centre.",
        )
    if is_active and not parent.is_active:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="An active centre must have an active parent centre.",
        )


def clone_parent_catalogue(
    db: Session, source_parent_id: str, target_parent_id: str, actor_id: str
) -> None:
    """Clone a source parent's complete area tree into another parent scope."""
    source = db.get(Centre, source_parent_id)
    target = db.get(Centre, target_parent_id)
    if source is None or target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Catalogue centre not found"
        )
    for centre in (source, target):
        if centre.classification != CentreClassification.SATSANG or (
            centre.hierarchy_role != CentreHierarchyRole.PARENT
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Catalogue ownership requires Satsang parent centres.",
            )
    if source.id == target.id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Catalogue source and target must be different centres.",
        )

    source_nodes = db.exec(
        select(SevaArea)
        .where(SevaArea.parent_centre_id == source.id)
        .order_by(SevaArea.depth, SevaArea.sort_order, SevaArea.id)
    ).all()
    parent_map: dict[str, str] = {}
    for source_node in source_nodes:
        existing = db.exec(
            select(SevaArea).where(
                SevaArea.parent_centre_id == target.id,
                SevaArea.code == source_node.code,
            )
        ).first()
        if existing is not None:
            parent_map[source_node.id] = existing.id
            continue
        node = SevaArea(
            parent_centre_id=target.id,
            parent_id=parent_map.get(source_node.parent_id),
            event_type_id=source_node.event_type_id,
            name=source_node.name,
            code=source_node.code,
            depth=source_node.depth,
            sort_order=source_node.sort_order,
            is_active=source_node.is_active,
            created_by=actor_id,
            updated_by=actor_id,
        )
        db.add(node)
        db.flush()
        parent_map[source_node.id] = node.id
