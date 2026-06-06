"""Waitlist endpoints.

GET  /waitlist       — list waitlist entries (filterable by centre_id, waitlist_type_id, status)
POST /waitlist       — add a member to a waitlist
GET  /waitlist/{id}  — get a single waitlist entry with restrictions and contact attempts
"""

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import CurrentUser, SessionDep
from app.models.waitlist import WaitlistEntryCreate, WaitlistEntryRead

router = APIRouter(prefix="/waitlist", tags=["waitlist"])


@router.get("", response_model=list[WaitlistEntryRead])
def list_waitlist(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    centre_id: str | None = Query(default=None),
    waitlist_type_id: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, le=200),
    offset: int = Query(default=0),
) -> list[WaitlistEntryRead]:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet")


@router.post("", response_model=WaitlistEntryRead, status_code=status.HTTP_201_CREATED)
def add_to_waitlist(
    *, db: SessionDep, current_user: CurrentUser, body: WaitlistEntryCreate
) -> WaitlistEntryRead:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet")


@router.get("/{entry_id}", response_model=WaitlistEntryRead)
def get_waitlist_entry(
    *, db: SessionDep, current_user: CurrentUser, entry_id: str
) -> WaitlistEntryRead:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet")
