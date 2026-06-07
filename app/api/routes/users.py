"""User and role management endpoints.

GET  /users/me          — current authenticated user profile
GET  /users             — list users (admin only)
POST /users/sync        — upsert user from Clerk webhook payload
GET  /users/{id}/roles  — list centre roles for a user
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlmodel import SQLModel, select

from app.api.deps import CurrentUser, SessionDep, require_permission
from app.models.user import RoleRead, User, UserRead

router = APIRouter(prefix="/users", tags=["users"])


class UserRef(SQLModel):
    id: str
    name: str


@router.get("/me", response_model=UserRead)
def get_me(*, db: SessionDep, current_user: CurrentUser) -> UserRead:
    # Authenticated-only (no permission gate): every signed-in user may read
    # their own profile. Full implementation lands in Phase C.
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet")


@router.get(
    "",
    response_model=list[UserRef],
    # The {id, name} picker drives caller/assignee selection in the waitlist and
    # rotation flows, so anyone who can write those (or read users) may load it.
    dependencies=[Depends(require_permission("user.read", "waitlist.write", "rotation.write"))],
)
def list_users(*, db: SessionDep, current_user: CurrentUser) -> list[UserRef]:
    """Active users as {id, name} — for caller / assignee pickers.

    name = first+last, falling back to email when no name is recorded.
    """
    users = db.exec(
        select(User).where(User.is_active == True)  # noqa: E712
    ).all()
    refs: list[UserRef] = []
    for u in users:
        name = " ".join(p for p in (u.first_name, u.last_name) if p).strip()
        refs.append(UserRef(id=u.id, name=name or u.email))
    refs.sort(key=lambda r: r.name.lower())
    return refs


@router.get(
    "/{user_id}/roles",
    response_model=list[RoleRead],
    dependencies=[Depends(require_permission("user.read", "role.assign"))],
)
def get_user_roles(
    *, db: SessionDep, current_user: CurrentUser, user_id: str
) -> list[RoleRead]:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet")
