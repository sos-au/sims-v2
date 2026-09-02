"""Centre hierarchy validation and lifecycle rules."""

from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlmodel import Session

from app.models.centre import Centre, CentreType


def validate_parent_assignment(
    db: Session,
    *,
    centre_id: str | None,
    centre_type: CentreType,
    parent_centre_id: str | None,
    is_active: bool,
) -> None:
    """Validate centre type, parent state and the complete ancestor chain."""
    if centre_type == CentreType.PARENT and parent_centre_id is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Parent centres must not have a parent centre.",
        )
    if centre_type == CentreType.SATELLITE and parent_centre_id is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Satellite centres require an active parent centre.",
        )
    if parent_centre_id is None:
        return
    if centre_id is not None and parent_centre_id == centre_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A centre must not be its own parent.",
        )

    parent = db.get(Centre, parent_centre_id)
    if parent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Parent centre not found")
    if not parent.is_active and is_active:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="An active centre must have an active parent centre.",
        )
    if parent.centre_type != CentreType.PARENT:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A satellite parent must be a parent centre.",
        )

    visited: set[str] = set()
    current_id: str | None = parent.id
    while current_id is not None:
        if current_id in visited or (centre_id is not None and current_id == centre_id):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Centre parent assignment would create a cycle.",
            )
        visited.add(current_id)
        current_id = db.execute(
            text("SELECT parent_centre_id FROM centre WHERE id = :id"),
            {"id": current_id},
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
