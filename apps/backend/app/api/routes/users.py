"""User and role management endpoints.

POST   /users/sync                       — Clerk (Svix) webhook: upsert user, assign default role
GET    /users/me                         — current user + roles + permissions + centres
GET    /users                            — {id, name} list for caller/assignee pickers
GET    /users/{id}/roles                 — a user's role assignments
POST   /users/{id}/roles                 — assign a role (gated role.assign)
DELETE /users/{id}/roles/{assignment_id} — revoke a role assignment (gated role.assign)
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlmodel import SQLModel, select

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    assert_centre_access,
    require_permission,
)
from app.core.config import settings
from app.core.security import verify_clerk_webhook
from app.models.user import Role, User, UserCentreRole
from app.services import audit_service
from app.services.auth import maybe_bootstrap_admin

router = APIRouter(prefix="/users", tags=["users"])


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class UserRef(SQLModel):
    id: str
    name: str


class MeResponse(SQLModel):
    id: str
    clerk_user_id: str
    email: str
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    is_active: bool
    roles: list[str] = []
    permissions: list[str] = []
    centre_ids: list[str] = []
    is_national: bool = False


class UserRoleAssignment(SQLModel):
    """A single UserCentreRole row, enriched for the admin UI."""

    id: str  # the assignment id (used to revoke)
    role_id: str
    role_name: str
    is_national: bool
    centre_id: Optional[str] = None
    centre_name: Optional[str] = None
    granted_at: datetime
    granted_by: Optional[str] = None
    expires_at: Optional[datetime] = None


class RoleAssignmentCreate(SQLModel):
    role_id: Optional[str] = None
    role_name: Optional[str] = None  # either role_id or role_name
    centre_id: Optional[str] = None
    expires_at: Optional[datetime] = None


# ---------------------------------------------------------------------------
# POST /users/sync — Clerk webhook (NOT permission-gated; verified by signature)
# ---------------------------------------------------------------------------


def _primary_email(data: dict) -> Optional[str]:
    """Pull the primary email address out of a Clerk user payload."""
    emails = data.get("email_addresses") or []
    primary_id = data.get("primary_email_address_id")
    for e in emails:
        if e.get("id") == primary_id:
            return e.get("email_address")
    return emails[0].get("email_address") if emails else None


@router.post("/sync", status_code=status.HTTP_200_OK)
async def clerk_webhook(
    *,
    request: Request,
    db: SessionDep,
    svix_id: Optional[str] = Header(default=None, alias="svix-id"),
    svix_timestamp: Optional[str] = Header(default=None, alias="svix-timestamp"),
    svix_signature: Optional[str] = Header(default=None, alias="svix-signature"),
) -> dict:
    """Upsert a User from a Clerk user.* webhook and grant the default role.

    Signature is verified with the configured Svix secret. When no secret is
    configured the webhook is accepted **only in development** (so local Clerk
    forwarding works); in any other environment an unconfigured secret rejects.
    """
    body = await request.body()

    secret = settings.CLERK_WEBHOOK_SECRET
    if secret:
        if not verify_clerk_webhook(
            secret, body, svix_id or "", svix_timestamp or "", svix_signature or ""
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid webhook signature.",
            )
    elif settings.APP_ENV != "development":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Webhook secret not configured.",
        )

    try:
        event = json.loads(body)
    except json.JSONDecodeError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON body.")

    event_type = event.get("type", "")
    data = event.get("data") or {}
    clerk_user_id = data.get("id")
    if not clerk_user_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Missing user id.")

    user = db.exec(select(User).where(User.clerk_user_id == clerk_user_id)).first()

    if event_type == "user.deleted":
        if user is not None:
            user.is_active = False
            db.add(user)
            db.commit()
        return {"status": "ok", "action": "deactivated"}

    email = _primary_email(data) or (user.email if user else None)
    first_name = data.get("first_name")
    last_name = data.get("last_name")

    if user is None:
        if not email:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="No email on payload."
            )
        user = User(
            clerk_user_id=clerk_user_id,
            email=email,
            first_name=first_name,
            last_name=last_name,
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        # Bootstrap: the founding admin(s) listed in BOOTSTRAP_ADMIN_EMAILS get
        # NATIONAL_ADMIN on first sign-in instead of the default role — this is
        # how the very first admin is created without manual SQL.
        if maybe_bootstrap_admin(db, user):
            return {
                "status": "ok",
                "action": "created",
                "user_id": user.id,
                "default_role": "NATIONAL_ADMIN",
                "bootstrapped": True,
            }

        # Otherwise: the seeded is_default role (VIEWER) with centre_id = NULL →
        # NO scope. They see nothing until an admin assigns a real, scoped role.
        default_role = db.exec(select(Role).where(Role.is_default == True)).first()  # noqa: E712
        if default_role is not None:
            db.add(
                UserCentreRole(
                    user_id=user.id,
                    role_id=default_role.id,
                    centre_id=None,
                    granted_by=None,
                )
            )
            db.commit()
        return {
            "status": "ok",
            "action": "created",
            "user_id": user.id,
            "default_role": default_role.name if default_role else None,
            "default_role_scope": "none (centre_id=NULL)",
        }

    # Existing user → update profile fields.
    if email:
        user.email = email
    if first_name is not None:
        user.first_name = first_name
    if last_name is not None:
        user.last_name = last_name
    db.add(user)
    db.commit()
    # Late bootstrap: a pre-existing user with no roles whose email is now in the
    # bootstrap list gets promoted on their next sync.
    bootstrapped = maybe_bootstrap_admin(db, user)
    return {"status": "ok", "action": "updated", "user_id": user.id, "bootstrapped": bootstrapped}


# ---------------------------------------------------------------------------
# GET /users/me — authenticated-only
# ---------------------------------------------------------------------------


@router.get("/me", response_model=MeResponse)
def get_me(*, db: SessionDep, current_user: CurrentUser, access: CurrentAccess) -> MeResponse:
    """The current user with their roles, effective permissions and centre scope."""
    return MeResponse(
        id=current_user.id,
        clerk_user_id=current_user.clerk_user_id,
        email=current_user.email,
        first_name=current_user.first_name,
        last_name=current_user.last_name,
        is_active=current_user.is_active,
        roles=list(access.role_names),
        permissions=sorted(access.all_permissions),
        centre_ids=sorted(access.centre_ids),
        is_national=access.is_national,
    )


# ---------------------------------------------------------------------------
# GET /users — {id, name} picker
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# Role assignments
# ---------------------------------------------------------------------------


def _assignment_view(db: SessionDep, ucr: UserCentreRole) -> UserRoleAssignment:
    role = db.get(Role, ucr.role_id)
    centre_name: Optional[str] = None
    if ucr.centre_id is not None:
        from app.models.centre import Centre

        centre = db.get(Centre, ucr.centre_id)
        centre_name = centre.name if centre else None
    return UserRoleAssignment(
        id=ucr.id,
        role_id=ucr.role_id,
        role_name=role.name if role else "?",
        is_national=role.is_national if role else False,
        centre_id=ucr.centre_id,
        centre_name=centre_name,
        granted_at=ucr.granted_at,
        granted_by=ucr.granted_by,
        expires_at=ucr.expires_at,
    )


@router.get(
    "/{user_id}/roles",
    response_model=list[UserRoleAssignment],
    dependencies=[Depends(require_permission("user.read", "role.assign"))],
)
def get_user_roles(
    *, db: SessionDep, current_user: CurrentUser, user_id: str
) -> list[UserRoleAssignment]:
    """List a user's role assignments (enriched with role + centre names)."""
    if db.get(User, user_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    rows = db.exec(select(UserCentreRole).where(UserCentreRole.user_id == user_id)).all()
    return [_assignment_view(db, r) for r in rows]


@router.post(
    "/{user_id}/roles",
    response_model=UserRoleAssignment,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("role.assign"))],
)
def assign_role(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    user_id: str,
    body: RoleAssignmentCreate,
) -> UserRoleAssignment:
    """Assign a role to a user, optionally scoped to a centre and time-boxed.

    A national assigner may grant any role in any centre. A centre-scoped
    assigner (CENTRE_ADMIN) may only grant **non-national** roles within a
    centre they themselves hold.
    """
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    if body.role_id:
        role = db.get(Role, body.role_id)
    elif body.role_name:
        role = db.exec(select(Role).where(Role.name == body.role_name)).first()
    else:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide role_id or role_name.",
        )
    if role is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Role not found")

    # Centre-scoped assigners can only grant non-national roles within their own
    # centre(s); national assigners are unrestricted.
    if not access.is_national:
        if role.is_national:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only a national admin can assign a national role.",
            )
        assert_centre_access(access, body.centre_id)

    assignment = UserCentreRole(
        user_id=user_id,
        role_id=role.id,
        centre_id=body.centre_id,
        expires_at=body.expires_at,
        granted_by=current_user.id,
    )
    db.add(assignment)

    audit_service.record_audit(
        db,
        entity_type="user",
        entity_id=user_id,
        action="grant",
        actor_id=current_user.id,
        centre_id=body.centre_id,
        field="role",
        new_value=role.name,
    )

    db.commit()
    db.refresh(assignment)
    return _assignment_view(db, assignment)


@router.delete(
    "/{user_id}/roles/{assignment_id}",
    dependencies=[Depends(require_permission("role.assign"))],
)
def revoke_role(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    user_id: str,
    assignment_id: str,
) -> dict:
    """Revoke a role assignment. Centre-scoped assigners are limited to their
    own centres' non-national assignments."""
    assignment = db.get(UserCentreRole, assignment_id)
    if assignment is None or assignment.user_id != user_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")

    role = db.get(Role, assignment.role_id)
    if not access.is_national:
        if role is not None and role.is_national:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only a national admin can revoke a national role.",
            )
        assert_centre_access(access, assignment.centre_id)

    audit_service.record_audit(
        db,
        entity_type="user",
        entity_id=user_id,
        action="revoke",
        actor_id=current_user.id,
        centre_id=assignment.centre_id,
        field="role",
        old_value=role.name if role else None,
    )

    db.delete(assignment)
    db.commit()
    return {"status": "revoked", "assignment_id": assignment_id}
