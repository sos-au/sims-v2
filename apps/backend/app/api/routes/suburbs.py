"""Suburb reference data — for the state-scoped suburb dropdown on sangat forms.

GET /suburbs?state=VIC  -> [{name, postcode, state}] ordered by name.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlmodel import SQLModel, select

from app.api.deps import CurrentUser, SessionDep, require_permission
from app.models.suburb import Suburb

router = APIRouter(prefix="/suburbs", tags=["suburbs"])


class SuburbOption(SQLModel):
    name: str
    postcode: str | None = None
    state: str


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
    stmt = select(Suburb)
    if state:
        stmt = stmt.where(Suburb.state == state)
    rows = db.exec(stmt.order_by(Suburb.name)).all()
    return [SuburbOption(name=r.name, postcode=r.postcode, state=r.state.value) for r in rows]
