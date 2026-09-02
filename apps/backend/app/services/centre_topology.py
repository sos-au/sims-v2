"""Centre hierarchy validation and lifecycle rules."""

from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlmodel import Session

from app.models.centre import Centre, CentreClassification, CentreHierarchyRole
from app.services.catalogue_scope import validate_centre_topology


def validate_parent_assignment(
    db: Session,
    *,
    centre_id: str | None,
    centre_type: CentreHierarchyRole,
    parent_centre_id: str | None,
    is_active: bool,
) -> None:
    """Validate legacy hierarchy arguments while using the new topology rules."""
    if centre_id is not None and centre_id == parent_centre_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A centre must not be its own parent.",
        )
    validate_centre_topology(
        db,
        CentreClassification.SATSANG,
        centre_type,
        parent_centre_id,
    )
    if parent_centre_id is not None and is_active:
        parent = db.get(Centre, parent_centre_id)
        if parent is not None and not parent.is_active:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="An active centre must have an active parent centre.",
            )
    visited: set[str] = set()
    current_id: str | None = parent_centre_id
    while current_id is not None:
        if current_id in visited or (centre_id is not None and current_id == centre_id):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Centre parent assignment would create a cycle.",
            )
        visited.add(current_id)
        current_id = db.execute(
            text("SELECT parent_centre_id FROM centre WHERE id = :id"), {"id": current_id}
        ).scalar()
        if len(visited) > 100:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Centre hierarchy exceeds the supported depth.",
            )


def assert_can_deactivate(db: Session, centre: Centre) -> None:
    if not centre.is_active:
        return
    active_child = db.execute(
        text("SELECT id FROM centre WHERE parent_centre_id = :id AND is_active = 1 LIMIT 1"),
        {"id": centre.id},
    ).first()
    if active_child is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Deactivate active satellite centres before deactivating their parent.",
        )
