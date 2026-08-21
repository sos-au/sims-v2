"""User and role management endpoints.

POST   /users                            — provision local user
POST   /users/{id}/password              — admin-mediated password reset (privileged)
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

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import Field
from sqlalchemy import or_, update
from sqlalchemy.exc import IntegrityError
from sqlmodel import SQLModel, select

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    assert_centre_access,
    require_permission,
    require_privileged_permission,
)
from app.core.time import as_utc, utc_now
from app.models.centre import Centre
from app.models.user import Role, User, UserCentreRole
from app.services import audit_service, local_auth
from app.services.role_management import role_permission_codes

router = APIRouter(prefix="/users", tags=["users"])


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class UserRef(SQLModel):
    id: str
    name: str


class MeResponse(SQLModel):
    id: str
    username: str
    email: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    is_active: bool
    roles: list[str] = []
    permissions: list[str] = []
    national_permissions: list[str] = []
    permissions_by_centre: dict[str, list[str]] = {}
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
    valid_from: datetime
    expires_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None
    grant_source: str


class RoleAssignmentCreate(SQLModel):
    role_id: Optional[str] = None
    role_name: Optional[str] = None  # either role_id or role_name
    centre_id: Optional[str] = None
    valid_from: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    grant_source: str = "ADMIN"
    role_version: Optional[int] = Field(default=None, ge=1)


class UserCreate(SQLModel):
    username: str
    password: str
    email: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None


class UserCreateResponse(SQLModel):
    id: str
    username: str
    email: str | None = None
    default_role: str | None = None
    default_role_scope: str | None = None


class AdminPasswordReset(SQLModel):
    new_password: str


@router.post(
    "",
    response_model=UserCreateResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_privileged_permission("user.write"))],
)
def create_user(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, body: UserCreate
) -> UserCreateResponse:
    try:
        user = local_auth.create_local_identity(
            db,
            username=body.username,
            password=body.password,
            email=body.email,
            first_name=body.first_name,
            last_name=body.last_name,
            audit_actor_id=current_user.id,
            allow_bootstrap=access.is_national and "user.write" in access.permissions_for(None),
            commit=False,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    default_role = db.exec(select(Role).where(Role.is_default == True)).first()  # noqa: E712
    existing_role = db.exec(select(UserCentreRole).where(UserCentreRole.user_id == user.id)).first()
    assigned_default_role: Role | None = None
    if default_role is not None and existing_role is None:
        db.add(
            UserCentreRole(
                user_id=user.id,
                role_id=default_role.id,
                centre_id=None,
                granted_by=current_user.id,
            )
        )
        assigned_default_role = default_role
    audit_service.record_registered(
        db,
        action="user.create",
        entity_type="user",
        entity_id=user.id,
        actor_id=current_user.id,
        field="username",
        old_value=None,
        new_value=user.username,
    )
    if assigned_default_role is not None:
        audit_service.record_registered(
            db,
            action="user.role_grant",
            entity_type="user",
            entity_id=user.id,
            actor_id=current_user.id,
            field="role",
            new_value=assigned_default_role.name,
            reason="default_role",
        )
    db.commit()
    return UserCreateResponse(
        id=user.id,
        username=user.username,
        email=user.email,
        default_role=assigned_default_role.name if assigned_default_role else None,
        default_role_scope="none (centre_id=NULL)" if assigned_default_role else None,
    )


@router.post(
    "/{user_id}/password",
    dependencies=[Depends(require_privileged_permission("user.write"))],
)
def admin_reset_password(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    user_id: str,
    body: AdminPasswordReset,
) -> dict:
    """Admin-mediated password reset (Plan 16 Package 3).

    Sets a new local credential, revokes all of the target's sessions (and bumps
    ``security_version``), and writes an audit event. There is no self-service
    token/email recovery for the local release.
    """
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    now = utc_now()
    target_assignments = db.exec(
        select(UserCentreRole, Role)
        .join(Role, Role.id == UserCentreRole.role_id)
        .where(
            UserCentreRole.user_id == target.id,
            UserCentreRole.valid_from <= now,
            (UserCentreRole.expires_at.is_(None) | (UserCentreRole.expires_at > now)),
            UserCentreRole.revoked_at.is_(None),
        )
    ).all()
    target_has_national_role = any(role.is_national for _assignment, role in target_assignments)
    target_centres = {
        assignment.centre_id
        for assignment, role in target_assignments
        if not role.is_national and assignment.centre_id is not None
    }
    national_user_write = "user.write" in access.permissions_for(None)
    if target_has_national_role:
        can_reset_all = national_user_write
    elif target_centres:
        can_reset_all = national_user_write or all(
            "user.write" in access.permissions_for(centre_id) for centre_id in target_centres
        )
    else:
        can_reset_all = "user.write" in access.permissions_for(None)
    if not can_reset_all:
        audit_service.record_audit(
            db,
            entity_type="user",
            entity_id=target.id,
            action="user.password_reset.denied",
            actor_id=current_user.id,
            field="scope",
            old_value=None,
            new_value="outside_centre_scope",
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Password reset is outside your centre scope.",
        )
    try:
        local_auth.ensure_local_credential(db, target, body.new_password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    audit_service.record_registered(
        db,
        action="user.password_reset",
        entity_type="user",
        entity_id=target.id,
        actor_id=current_user.id,
        field="local_credential",
        old_value=None,
        new_value="reset",
    )
    # ensure_local_credential does not commit; revoke_all commits credential + bump.
    db.add(target)
    db.flush()
    local_auth.revoke_all_user_sessions(db, target)
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# GET /users/me — authenticated-only
# ---------------------------------------------------------------------------


@router.get("/me", response_model=MeResponse)
def get_me(*, db: SessionDep, current_user: CurrentUser, access: CurrentAccess) -> MeResponse:
    """The current user with their roles, effective permissions and centre scope."""
    return MeResponse(
        id=current_user.id,
        username=current_user.username,
        email=current_user.email,
        first_name=current_user.first_name,
        last_name=current_user.last_name,
        is_active=current_user.is_active,
        roles=list(access.role_names),
        permissions=sorted(access.all_permissions),
        national_permissions=sorted(access.national_permissions),
        permissions_by_centre={
            centre_id: sorted(access.permissions_for(centre_id)) for centre_id in access.centre_ids
        },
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
def list_users(*, db: SessionDep, access: CurrentAccess) -> list[UserRef]:
    """Active users as {id, name} — for caller / assignee pickers.

    name = first+last, falling back to username when no name is recorded.
    """
    statement = select(User).where(User.is_active == True)  # noqa: E712
    if not access.is_national:
        if not access.centre_ids:
            return []
        now = utc_now()
        statement = (
            statement.join(UserCentreRole, UserCentreRole.user_id == User.id)
            .where(
                UserCentreRole.centre_id.in_(access.centre_ids),
                UserCentreRole.revoked_at.is_(None),
                UserCentreRole.valid_from <= now,
                or_(UserCentreRole.expires_at.is_(None), UserCentreRole.expires_at > now),
            )
            .distinct()
        )
    users = db.exec(statement).all()
    refs: list[UserRef] = []
    for u in users:
        name = " ".join(p for p in (u.first_name, u.last_name) if p).strip()
        refs.append(UserRef(id=u.id, name=name or u.username))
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
        valid_from=ucr.valid_from,
        expires_at=ucr.expires_at,
        revoked_at=ucr.revoked_at,
        grant_source=ucr.grant_source,
    )


@router.get(
    "/{user_id}/roles",
    response_model=list[UserRoleAssignment],
    dependencies=[Depends(require_permission("user.read", "role.assign"))],
)
def get_user_roles(
    *, db: SessionDep, access: CurrentAccess, user_id: str
) -> list[UserRoleAssignment]:
    """List a user's role assignments (enriched with role + centre names)."""
    if db.get(User, user_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    statement = select(UserCentreRole).where(
        UserCentreRole.user_id == user_id,
        UserCentreRole.revoked_at.is_(None),
    )
    if not access.is_national:
        if not access.centre_ids:
            return []
        now = utc_now()
        statement = statement.where(UserCentreRole.centre_id.in_(access.centre_ids))
        statement = statement.where(
            UserCentreRole.valid_from <= now,
            or_(UserCentreRole.expires_at.is_(None), UserCentreRole.expires_at > now),
        )
    rows = db.exec(statement).all()
    return [_assignment_view(db, r) for r in rows]


@router.post(
    "/{user_id}/roles",
    response_model=UserRoleAssignment,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_privileged_permission("role.assign"))],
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
        db.execute(update(Role).where(Role.id == body.role_id).values(version=Role.version))
        role = db.exec(select(Role).where(Role.id == body.role_id).with_for_update()).first()
    elif body.role_name:
        role_id = db.exec(select(Role.id).where(Role.name == body.role_name)).first()
        if role_id is not None:
            db.execute(update(Role).where(Role.id == role_id).values(version=Role.version))
        role = db.exec(select(Role).where(Role.name == body.role_name).with_for_update()).first()
    else:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Provide role_id or role_name.",
        )
    if role is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Role not found")
    if body.role_version is not None and body.role_version != role.version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This role changed elsewhere. Reload it before assigning.",
        )
    if not role.is_active:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Role is archived.")
    if role.is_national and body.centre_id is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="National roles apply to all centres and cannot select a centre.",
        )
    if not role.is_national and body.centre_id is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Choose a centre for this role.",
        )
    if body.centre_id is not None:
        centre = db.get(Centre, body.centre_id)
        if centre is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Centre not found.")
        if not centre.is_active:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Centre is inactive.")
    if role.owner_centre_id is not None and body.centre_id != role.owner_centre_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This role can only be used in its owning centre.",
        )
    if body.grant_source != "ADMIN":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Role assignments created through this endpoint must use ADMIN source.",
        )

    assignment_scope = None if role.is_national else body.centre_id
    if "role.assign" not in access.permissions_for(assignment_scope):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Requires permission in this assignment scope: role.assign",
        )
    if not role.is_national:
        assert_centre_access(access, body.centre_id)

    valid_from = as_utc(body.valid_from) if body.valid_from is not None else utc_now()
    expires_at = as_utc(body.expires_at) if body.expires_at is not None else None
    if expires_at is not None and expires_at <= valid_from:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="expires_at must be later than valid_from.",
        )
    existing = db.exec(
        select(UserCentreRole).where(
            UserCentreRole.user_id == user_id,
            UserCentreRole.role_id == role.id,
            UserCentreRole.centre_id == body.centre_id,
            UserCentreRole.revoked_at.is_(None),
        )
    ).all()
    for row in existing:
        overlaps_end = row.expires_at is None or valid_from < row.expires_at
        starts_before_end = expires_at is None or row.valid_from < expires_at
        if overlaps_end and starts_before_end:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An overlapping active role placement already exists.",
            )

    if role.is_national:
        grant_ceiling = access.permissions_for(None)
    else:
        grant_ceiling = access.permissions_for(body.centre_id)
    outside_ceiling = sorted(set(role_permission_codes(db, role.id)) - grant_ceiling)
    if outside_ceiling:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This role includes permissions outside your own access ceiling.",
        )

    assignment = UserCentreRole(
        user_id=user_id,
        role_id=role.id,
        centre_id=body.centre_id,
        valid_from=valid_from,
        expires_at=expires_at,
        grant_source="ADMIN",
        granted_by=current_user.id,
    )
    db.add(assignment)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This role assignment could not be created.",
        ) from exc

    audit_service.record_registered(
        db,
        action="user.role_grant",
        entity_type="user",
        entity_id=user_id,
        actor_id=current_user.id,
        centre_id=body.centre_id,
        field="role_assignment",
        new_value=json.dumps(
            {
                "assignment_id": assignment.id,
                "role": role.name,
                "role_version": role.version,
                "valid_from": valid_from.isoformat(),
                "expires_at": expires_at.isoformat() if expires_at else None,
                "grant_source": assignment.grant_source,
            },
            sort_keys=True,
        ),
        subject_version=role.version,
    )

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A role assignment with this user, role and centre already exists.",
        ) from exc
    db.refresh(assignment)
    return _assignment_view(db, assignment)


@router.delete(
    "/{user_id}/roles/{assignment_id}",
    dependencies=[Depends(require_privileged_permission("role.assign"))],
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
    db.execute(
        update(UserCentreRole)
        .where(UserCentreRole.id == assignment_id, UserCentreRole.user_id == user_id)
        .values(updated_at=UserCentreRole.updated_at)
    )
    assignment = db.exec(
        select(UserCentreRole)
        .where(UserCentreRole.id == assignment_id, UserCentreRole.user_id == user_id)
        .with_for_update()
    ).first()
    if assignment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")
    if assignment.revoked_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Assignment is already revoked."
        )

    role = db.get(Role, assignment.role_id)
    assignment_scope = None if role is None or role.is_national else assignment.centre_id
    if "role.assign" not in access.permissions_for(assignment_scope):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Requires permission in this assignment scope: role.assign",
        )
    if role is not None and not role.is_national:
        assert_centre_access(access, assignment.centre_id)

    audit_service.record_registered(
        db,
        action="user.role_revoke",
        entity_type="user",
        entity_id=user_id,
        actor_id=current_user.id,
        centre_id=assignment.centre_id,
        field="role_assignment",
        old_value=json.dumps(
            {
                "assignment_id": assignment.id,
                "role": role.name if role else None,
                "role_version": role.version if role else None,
                "valid_from": assignment.valid_from.isoformat(),
                "expires_at": assignment.expires_at.isoformat() if assignment.expires_at else None,
                "grant_source": assignment.grant_source,
            },
            sort_keys=True,
        ),
        subject_version=role.version if role else None,
    )

    assignment.revoked_at = utc_now()
    assignment.revoked_by = current_user.id
    assignment.updated_by = current_user.id
    assignment.updated_at = utc_now()
    db.add(assignment)
    db.commit()
    return {"status": "revoked", "assignment_id": assignment_id}
