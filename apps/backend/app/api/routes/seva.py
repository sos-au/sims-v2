"""Seva (assignment) endpoints.

GET    /seva/{id}  — get a single seva record (enriched)
PATCH  /seva/{id}  — update a seva (serves both "edit" and "finish")

Seva are created and listed per-sevadar under
``/sevadars/{sevadar_id}/seva`` (see ``sevadars.py``); the nontrivial logic
lives in ``app/services/seva_service.py``.

"Finish" a seva = PATCH with ``{"status": "CLOSED", "end_date": "<date>"}``.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import text

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    assert_centre_access,
    require_permission,
)
from app.models.seva import Seva
from app.services import seva_service
from app.services.seva_service import SevaRecord, SevaUpdateBody

router = APIRouter(prefix="/seva", tags=["seva"])


def _seva_centre_id(db, seva_id: str) -> str | None:
    """Resolve owning centre of seva (seva -> sevadar -> sangat person)."""
    row = db.execute(
        text(
            "SELECT m.centre_id FROM seva sv "
            "JOIN sevadar s ON s.id = sv.sevadar_id "
            "JOIN sangat m ON m.id = s.sangat_id WHERE sv.id = :sid"
        ),
        {"sid": seva_id},
    ).first()
    return row[0] if row else None


@router.get(
    "/{seva_id}",
    response_model=SevaRecord,
    dependencies=[Depends(require_permission("sevadar.read"))],
)
def get_seva(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, seva_id: str
) -> SevaRecord:
    """Get one seva, enriched with resolved area names + event name."""
    seva = db.get(Seva, seva_id)
    if seva is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Seva not found.")
    assert_centre_access(access, _seva_centre_id(db, seva_id))
    return seva_service._to_record(db, seva)


@router.patch(
    "/{seva_id}",
    response_model=SevaRecord,
    dependencies=[Depends(require_permission("sevadar.write"))],
)
def update_seva(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    seva_id: str,
    body: SevaUpdateBody,
) -> SevaRecord:
    """Update seva fields. Serves both "edit" and "finish".

    Body (all optional): ``seva_area_id``, ``role``, ``start_date``,
    ``end_date``, ``status``. Role/status are validated against the enums.
    """
    seva = db.get(Seva, seva_id)
    if seva is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Seva not found.")
    assert_centre_access(access, _seva_centre_id(db, seva_id))
    return seva_service.update_seva(db, seva_id, body, current_user.id)
