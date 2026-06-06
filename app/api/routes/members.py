"""Member endpoints.

GET  /members       — list members (filterable by centre_id, status)
POST /members       — create a new member
GET  /members/{id}  — get a single member with addresses
"""

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import CurrentUser, SessionDep
from app.models.member import MemberCreate, MemberRead

router = APIRouter(prefix="/members", tags=["members"])


@router.get("", response_model=list[MemberRead])
def list_members(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    centre_id: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, le=200),
    offset: int = Query(default=0),
) -> list[MemberRead]:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet")


@router.post("", response_model=MemberRead, status_code=status.HTTP_201_CREATED)
def create_member(
    *, db: SessionDep, current_user: CurrentUser, body: MemberCreate
) -> MemberRead:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet")


@router.get("/{member_id}", response_model=MemberRead)
def get_member(
    *, db: SessionDep, current_user: CurrentUser, member_id: str
) -> MemberRead:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet")
