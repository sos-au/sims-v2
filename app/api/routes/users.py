"""User and role management endpoints.

GET  /users/me          — current authenticated user profile
GET  /users             — list users (admin only)
POST /users/sync        — upsert user from Clerk webhook payload
GET  /users/{id}/roles  — list centre roles for a user
"""

from fastapi import APIRouter, HTTPException, status

from app.api.deps import CurrentUser, SessionDep
from app.models.user import RoleRead, UserRead

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me", response_model=UserRead)
def get_me(*, db: SessionDep, current_user: CurrentUser) -> UserRead:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet")


@router.get("", response_model=list[UserRead])
def list_users(*, db: SessionDep, current_user: CurrentUser) -> list[UserRead]:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet")


@router.get("/{user_id}/roles", response_model=list[RoleRead])
def get_user_roles(
    *, db: SessionDep, current_user: CurrentUser, user_id: str
) -> list[RoleRead]:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet")
