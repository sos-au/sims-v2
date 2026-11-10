"""User and role management endpoints.

POST   /users                            — provision local user
POST   /users/{id}/password              — admin-mediated password reset (privileged)
PATCH  /users/{id}/status                — activate or deactivate local user (privileged)
GET    /users/me                         — current user + roles + permissions + centres
GET    /users                            — {id, name} list for caller/assignee pickers
GET    /users/{id}/roles                 — a user's role assignments
POST   /users/{id}/roles                 — assign a role (gated role.assign)
DELETE /users/{id}/roles/{assignment_id} — revoke a role assignment (gated role.assign)
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import Field, field_validator
from sqlalchemy import and_, delete, func, or_
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlmodel import SQLModel, select

from app.api.deps import (
    CurrentAccess,
    CurrentAuthSession,
    CurrentUser,
    SessionDep,
    assert_centre_access,
    require_permission,
    require_privileged_permission,
)
from app.core.time import as_utc, utc_now
from app.models.audit_log import AuditDenialCoalesce
from app.models.centre import Centre
from app.models.user import Permission, Role, RolePermission, User, UserCentreRole
from app.services import audit_service, local_auth
from app.services.display_time import database_time_zone
from app.services.identifiers import DatabaseCentreNotConfigured, database_centre_id
from app.services.role_management import (
    lock_national_admin_guard,
    role_label,
    role_permission_codes,
)

router = APIRouter(prefix="/users", tags=["users"])


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class UserRef(SQLModel):
    id: str
    name: str


class RoleAssigneeRef(UserRef):
    username: str
    role_labels: list[str] = []


class UserDirectoryItem(UserRef):
    username: str
    email: Optional[str] = None
    is_active: bool = True
    can_manage_password: bool = False
    can_manage_status: bool = False


class UserProvisioningCentre(SQLModel):
    id: str
    name: str


class UserDirectoryQuery(SQLModel):
    search: str | None = Field(default=None, max_length=100)
    limit: int = Field(default=200, ge=1, le=500)
    offset: int = Field(default=0, ge=0, le=100_000)


class RoleAssigneeQuery(SQLModel):
    search: str | None = Field(default=None, max_length=100)
    limit: int = Field(default=200, ge=1, le=500)
    offset: int = Field(default=0, ge=0, le=100_000)


MAX_USER_PICKER_OFFSET = 100_000


class UserPickerQuery(SQLModel):
    limit: int = Field(default=500, ge=1, le=500)
    offset: int = Field(default=0, ge=0, le=MAX_USER_PICKER_OFFSET)
    centre_id: str | None = Field(default=None, max_length=36)


class UserProvisioningCentreQuery(SQLModel):
    search: str | None = Field(default=None, max_length=100)


class UserRoleHistoryQuery(SQLModel):
    include_scheduled: bool = False
    limit: int | None = Field(default=None, ge=1, le=500)
    offset: int | None = Field(default=None, ge=0, le=100_000)


class MeResponse(SQLModel):
    id: str
    username: str
    email: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    is_active: bool
    roles: list[str] = []
    role_labels: dict[str, str] = {}
    permissions: list[str] = []
    national_permissions: list[str] = []
    permissions_by_centre: dict[str, list[str]] = {}
    centre_ids: list[str] = []
    is_national: bool = False
    database_centre_id: Optional[str] = None
    database_centre_timezone: str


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


class UserRoleAssignmentPage(SQLModel):
    items: list[UserRoleAssignment]
    total: int
    limit: int
    offset: int
    has_next: bool


class RoleAssignmentCreate(SQLModel):
    role_id: Optional[str] = None
    role_name: Optional[str] = None  # either role_id or role_name
    centre_id: Optional[str] = None
    valid_from: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    grant_source: str = "ADMIN"
    role_version: Optional[int] = Field(default=None, ge=1)
    reason: str = Field(default="Legacy role assignment request.", min_length=5, max_length=500)

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 5:
            raise ValueError("Assignment reason is required.")
        return value


class RoleRevokeRequest(SQLModel):
    reason: str = Field(default="Legacy role revocation request.", min_length=5, max_length=500)

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 5:
            raise ValueError("Revocation reason is required.")
        return value


class UserCreate(SQLModel):
    username: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=15, max_length=128)
    email: Optional[str] = Field(default=None, max_length=255)
    first_name: Optional[str] = Field(default=None, max_length=100)
    last_name: Optional[str] = Field(default=None, max_length=100)
    centre_id: Optional[str] = None


class UserCreateResponse(SQLModel):
    id: str
    username: str
    email: str | None = None
    default_role: str | None = None
    default_role_scope: str | None = None


class AdminPasswordReset(SQLModel):
    new_password: str = Field(min_length=15, max_length=128)


class UserStatusUpdate(SQLModel):
    is_active: bool
    reason: str = Field(min_length=5, max_length=500)

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 5:
            raise ValueError("Status change reason is required.")
        return value


def _user_ref(user: User) -> UserRef:
    name = " ".join(p for p in (user.first_name, user.last_name) if p).strip()
    return UserRef(id=user.id, name=name or user.username)


def _role_assignee_ref(user: User) -> RoleAssigneeRef:
    name = " ".join(p for p in (user.first_name, user.last_name) if p).strip()
    return RoleAssigneeRef(id=user.id, name=name or user.username, username=user.username)


def _directory_item(
    user: User, *, can_manage_password: bool = False, can_manage_status: bool = False
) -> UserDirectoryItem:
    name = " ".join(p for p in (user.first_name, user.last_name) if p).strip()
    return UserDirectoryItem(
        id=user.id,
        name=name or user.username,
        username=user.username,
        email=user.email,
        is_active=user.is_active,
        can_manage_password=can_manage_password,
        can_manage_status=can_manage_status,
    )


def _user_name_order():
    return (
        func.lower(func.coalesce(User.first_name, User.username)),
        func.lower(func.coalesce(User.last_name, "")),
        func.lower(User.username),
    )


def _expand_centre_scope(db: SessionDep, centre_ids: set[str]) -> set[str]:
    parent_by_id = dict(db.exec(select(Centre.id, Centre.parent_centre_id)).all())
    expanded: set[str] = set()
    for centre_id in centre_ids:
        current_id: str | None = centre_id
        while current_id is not None and current_id not in expanded:
            expanded.add(current_id)
            current_id = parent_by_id.get(current_id)
    return expanded


def _national_admin_user_ids(
    db: SessionDep, *, permission_code: str | tuple[str, ...], non_expiring_only: bool
) -> set[str]:
    now = utc_now()
    statement = (
        select(UserCentreRole.user_id)
        .join(User, User.id == UserCentreRole.user_id)
        .join(Role, Role.id == UserCentreRole.role_id)
        .join(RolePermission, RolePermission.role_id == Role.id)
        .join(Permission, Permission.id == RolePermission.permission_id)
        .where(
            Role.is_national == True,  # noqa: E712
            Role.is_active == True,  # noqa: E712
            Permission.code.in_(
                (permission_code,) if isinstance(permission_code, str) else permission_code
            ),
            User.is_active == True,  # noqa: E712
            UserCentreRole.revoked_at.is_(None),
            UserCentreRole.valid_from <= now,
        )
    )
    if non_expiring_only:
        statement = statement.where(UserCentreRole.expires_at.is_(None))
    else:
        statement = statement.where(
            or_(UserCentreRole.expires_at.is_(None), UserCentreRole.expires_at > now)
        )
    return set(db.exec(statement.with_for_update()).all())


def _centre_user_write_user_ids(db: SessionDep, centre_id: str) -> set[str]:
    now = utc_now()
    statement = (
        select(UserCentreRole.user_id)
        .join(User, User.id == UserCentreRole.user_id)
        .join(Role, Role.id == UserCentreRole.role_id)
        .join(RolePermission, RolePermission.role_id == Role.id)
        .join(Permission, Permission.id == RolePermission.permission_id)
        .where(
            or_(
                UserCentreRole.centre_id == centre_id,
                and_(Role.is_national == True, UserCentreRole.centre_id.is_(None)),  # noqa: E712
            ),
            Permission.code == "user.write",
            Role.is_active == True,  # noqa: E712
            User.is_active == True,  # noqa: E712
            UserCentreRole.revoked_at.is_(None),
            UserCentreRole.valid_from <= now,
            or_(UserCentreRole.expires_at.is_(None), UserCentreRole.expires_at > now),
        )
    )
    return set(db.exec(statement.with_for_update()).all())


def _active_user_scope(db: SessionDep, target: User) -> tuple[bool, set[str]]:
    now = utc_now()
    assignments = db.exec(
        select(UserCentreRole, Role)
        .join(Role, Role.id == UserCentreRole.role_id)
        .join(Centre, Centre.id == UserCentreRole.centre_id, isouter=True)
        .where(
            UserCentreRole.user_id == target.id,
            UserCentreRole.valid_from <= now,
            (UserCentreRole.expires_at.is_(None) | (UserCentreRole.expires_at > now)),
            UserCentreRole.revoked_at.is_(None),
            Role.is_active == True,  # noqa: E712
            or_(Role.is_national == True, Centre.is_active == True),  # noqa: E712
        )
    ).all()
    return (
        any(role.is_national for _assignment, role in assignments),
        {
            assignment.centre_id
            for assignment, role in assignments
            if not role.is_national and assignment.centre_id is not None
        },
    )


def _scheduled_user_scope(db: SessionDep, target: User) -> tuple[bool, set[str]]:
    now = utc_now()
    assignments = db.exec(
        select(UserCentreRole, Role)
        .join(Role, Role.id == UserCentreRole.role_id)
        .join(Centre, Centre.id == UserCentreRole.centre_id, isouter=True)
        .where(
            UserCentreRole.user_id == target.id,
            UserCentreRole.valid_from > now,
            (UserCentreRole.expires_at.is_(None) | (UserCentreRole.expires_at > now)),
            UserCentreRole.revoked_at.is_(None),
            Role.is_active == True,  # noqa: E712
            or_(Role.is_national == True, Centre.is_active == True),  # noqa: E712
        )
    ).all()
    return (
        any(role.is_national for _assignment, role in assignments),
        {
            assignment.centre_id
            for assignment, role in assignments
            if not role.is_national and assignment.centre_id is not None
        },
    )


def _lock_user_scope(db: SessionDep, target: User) -> None:
    db.exec(select(User).where(User.id == target.id).with_for_update()).one()


def _can_manage_user(
    access: CurrentAccess,
    *,
    has_national_role: bool,
    centre_ids: set[str],
    permission: str,
) -> bool:
    if has_national_role:
        return permission in access.permissions_for(None)
    if centre_ids:
        return permission in access.permissions_for(None) or all(
            permission in access.permissions_for(centre_id) for centre_id in centre_ids
        )
    return permission in access.permissions_for(None)


def _can_manage_scheduled_scope(
    access: CurrentAccess,
    *,
    has_national_role: bool,
    centre_ids: set[str],
    permission: str,
) -> bool:
    if not has_national_role and not centre_ids:
        return True
    return _can_manage_user(
        access,
        has_national_role=has_national_role,
        centre_ids=centre_ids,
        permission=permission,
    )


def _user_mutation_capabilities(
    db: SessionDep, access: CurrentAccess, target: User
) -> tuple[bool, bool]:
    active_national, active_centres = _active_user_scope(db, target)
    scheduled_national, scheduled_centres = _scheduled_user_scope(db, target)
    can_manage_password = _can_manage_user(
        access,
        has_national_role=active_national,
        centre_ids=active_centres,
        permission="user.write",
    ) and _can_manage_scheduled_scope(
        access,
        has_national_role=scheduled_national,
        centre_ids=scheduled_centres,
        permission="user.write",
    )
    can_manage_status = _can_manage_user(
        access,
        has_national_role=active_national,
        centre_ids=active_centres,
        permission="user.delete",
    ) and _can_manage_scheduled_scope(
        access,
        has_national_role=scheduled_national,
        centre_ids=scheduled_centres,
        permission="user.delete",
    )
    return can_manage_password, can_manage_status


def _user_mutation_capability_map(
    db: SessionDep, access: CurrentAccess, user_ids: list[str]
) -> dict[str, tuple[bool, bool]]:
    now = utc_now()
    active_national: set[str] = set()
    scheduled_national: set[str] = set()
    active_centres: dict[str, set[str]] = {}
    scheduled_centres: dict[str, set[str]] = {}
    rows = db.exec(
        select(UserCentreRole, Role)
        .join(Role, Role.id == UserCentreRole.role_id)
        .join(Centre, Centre.id == UserCentreRole.centre_id, isouter=True)
        .where(
            UserCentreRole.user_id.in_(user_ids),
            UserCentreRole.revoked_at.is_(None),
            or_(UserCentreRole.expires_at.is_(None), UserCentreRole.expires_at > now),
            Role.is_active == True,  # noqa: E712
            or_(Role.is_national == True, Centre.is_active == True),  # noqa: E712
        )
    ).all()
    for assignment, role in rows:
        national_roles = scheduled_national if assignment.valid_from > now else active_national
        centre_scopes = scheduled_centres if assignment.valid_from > now else active_centres
        if role.is_national:
            national_roles.add(assignment.user_id)
        elif assignment.centre_id is not None:
            centre_scopes.setdefault(assignment.user_id, set()).add(assignment.centre_id)
    capabilities: dict[str, tuple[bool, bool]] = {}
    for user_id in user_ids:
        active_is_national = user_id in active_national
        scheduled_is_national = user_id in scheduled_national
        active_scope = active_centres.get(user_id, set())
        scheduled_scope = scheduled_centres.get(user_id, set())
        can_manage_password = _can_manage_user(
            access,
            has_national_role=active_is_national,
            centre_ids=active_scope,
            permission="user.write",
        ) and _can_manage_user(
            access,
            has_national_role=scheduled_is_national,
            centre_ids=scheduled_scope,
            permission="user.write",
        )
        can_manage_status = _can_manage_user(
            access,
            has_national_role=active_is_national,
            centre_ids=active_scope,
            permission="user.delete",
        ) and _can_manage_user(
            access,
            has_national_role=scheduled_is_national,
            centre_ids=scheduled_scope,
            permission="user.delete",
        )
        capabilities[user_id] = (can_manage_password, can_manage_status)
    return capabilities


def _record_user_status_denied(
    db: SessionDep,
    *,
    current_user: CurrentUser,
    target: User,
    body: UserStatusUpdate,
    reason: str,
    centre_id: str | None = None,
) -> None:
    audit_service.record_registered(
        db,
        action="user.status.denied",
        entity_type="user",
        entity_id=target.id,
        actor_id=current_user.id,
        centre_id=centre_id,
        field="is_active",
        old_value=target.is_active,
        new_value={"decision": "denied", "reason_code": reason},
        reason=body.reason,
    )
    db.commit()


def _record_privileged_denied(
    db: SessionDep,
    *,
    current_user: CurrentUser,
    entity_id: str,
    action: str,
    reason: str,
    audit_reason: str | None = None,
) -> None:
    audit_service.record_audit(
        db,
        entity_type="user",
        entity_id=entity_id,
        action=action,
        actor_id=current_user.id,
        field="permission",
        old_value=None,
        new_value={"decision": "denied", "reason_code": reason},
        reason=audit_reason,
    )
    db.commit()


def _record_password_reset_denied(
    db: SessionDep,
    *,
    current_user: CurrentUser,
    entity_id: str,
    field: str,
    new_value: object,
) -> None:
    now = utc_now()
    bucket = now.replace(second=0, microsecond=0).isoformat()
    gate_key = f"{bucket}:user.password_reset.denied:{current_user.id}"
    db.execute(
        delete(AuditDenialCoalesce).where(
            AuditDenialCoalesce.recorded_at < now - timedelta(minutes=2)
        )
    )
    db.add(AuditDenialCoalesce(key=gate_key, recorded_at=now))
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        message = str(exc.orig or exc).upper()
        if "UNIQUE" in message or "DUPLICATE" in message:
            return
        raise
    audit_service.record_audit(
        db,
        entity_type="user",
        entity_id=entity_id,
        action="user.password_reset.denied",
        actor_id=current_user.id,
        field=field,
        old_value=None,
        new_value=new_value,
    )
    db.commit()


@router.post(
    "",
    response_model=UserCreateResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_privileged_permission("user.write"))],
)
def create_user(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, body: UserCreate
) -> UserCreateResponse:
    provision_centre_id = body.centre_id
    has_global_user_write = "user.write" in access.permissions_for(None)
    if provision_centre_id is None and not has_global_user_write:
        authorised_centres = [
            centre_id
            for centre_id in access.centre_ids
            if "user.write" in access.permissions_for(centre_id)
        ]
        if provision_centre_id is None and len(authorised_centres) == 1:
            provision_centre_id = authorised_centres[0]
        if provision_centre_id not in authorised_centres:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Choose one centre where you have user.write access.",
            )
    if provision_centre_id is not None:
        centre = db.get(Centre, provision_centre_id)
        if centre is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Centre not found")
        if not centre.is_active or "user.write" not in access.permissions_for(provision_centre_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Account scope is outside your centre permissions.",
            )
    try:
        user = local_auth.create_local_identity(
            db,
            username=body.username,
            password=body.password,
            email=body.email,
            first_name=body.first_name,
            last_name=body.last_name,
            audit_actor_id=current_user.id,
            allow_bootstrap=(
                "NATIONAL_ADMIN" in access.role_names
                and "user.write" in access.permissions_for(None)
            ),
            commit=False,
        )
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username or email is already in use.",
        ) from exc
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
                centre_id=provision_centre_id,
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
        centre_id=provision_centre_id,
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
            centre_id=provision_centre_id,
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
        default_role_scope=(
            provision_centre_id or "none (centre_id=NULL)" if assigned_default_role else None
        ),
    )


@router.post(
    "/{user_id}/password",
)
def admin_reset_password(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    auth_session: CurrentAuthSession,
    user_id: str,
    body: AdminPasswordReset,
) -> dict:
    """Admin-mediated password reset (Plan 16 Package 3).

    Sets a new local credential, revokes all of the target's sessions (and bumps
    ``security_version``), and writes an audit event. There is no self-service
    token/email recovery for the local release.
    """
    try:
        require_privileged_permission("user.write")(access, auth_session)
    except HTTPException:
        _record_password_reset_denied(
            db,
            current_user=current_user,
            entity_id=user_id,
            field="permission",
            new_value={"decision": "denied", "reason_code": "privileged_assurance"},
        )
        raise
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    _lock_user_scope(db, target)
    target_has_national_role, target_centres = _active_user_scope(db, target)
    scheduled_national_role, scheduled_centres = _scheduled_user_scope(db, target)
    if not _can_manage_user(
        access,
        has_national_role=target_has_national_role,
        centre_ids=target_centres,
        permission="user.write",
    ) or not _can_manage_scheduled_scope(
        access,
        has_national_role=scheduled_national_role,
        centre_ids=scheduled_centres,
        permission="user.write",
    ):
        _record_password_reset_denied(
            db,
            current_user=current_user,
            entity_id=target.id,
            field="scope",
            new_value="outside_centre_scope",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Password reset is outside your centre scope.",
        )
    try:
        local_auth.ensure_local_credential(db, target, body.new_password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    audit_scope_is_national = target_has_national_role or scheduled_national_role
    audit_centres = target_centres | scheduled_centres
    audit_centre_ids = (
        [None] if audit_scope_is_national or not audit_centres else sorted(audit_centres)
    )
    for audit_centre_id in audit_centre_ids:
        audit_service.record_registered(
            db,
            action="user.password_reset",
            entity_type="user",
            entity_id=target.id,
            actor_id=current_user.id,
            centre_id=audit_centre_id,
            field="local_credential",
            old_value=None,
            new_value="reset",
        )
    # ensure_local_credential does not commit; revoke_all commits credential + bump.
    db.add(target)
    db.flush()
    local_auth.revoke_all_user_sessions(db, target)
    return {"status": "ok"}


@router.patch(
    "/{user_id}/status",
    response_model=UserDirectoryItem,
)
def update_user_status(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    auth_session: CurrentAuthSession,
    user_id: str,
    body: UserStatusUpdate,
) -> UserDirectoryItem:
    try:
        require_privileged_permission("user.delete")(access, auth_session)
    except HTTPException:
        audit_service.record_audit(
            db,
            entity_type="user",
            entity_id=user_id,
            action="user.status.denied",
            actor_id=current_user.id,
            field="permission",
            old_value=None,
            new_value={"decision": "denied", "reason_code": "privileged_assurance"},
            reason=body.reason,
        )
        db.commit()
        raise
    if not body.is_active:
        lock_national_admin_guard(db)
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    _lock_user_scope(db, target)
    if not body.is_active and target.id == current_user.id:
        _record_user_status_denied(
            db,
            current_user=current_user,
            target=target,
            body=body,
            reason="self_deactivation_blocked",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot deactivate your own account.",
        )
    has_national_role, centre_ids = _active_user_scope(db, target)
    scheduled_national_role, scheduled_centres = _scheduled_user_scope(db, target)
    if not _can_manage_user(
        access,
        has_national_role=has_national_role,
        centre_ids=centre_ids,
        permission="user.delete",
    ) or not _can_manage_scheduled_scope(
        access,
        has_national_role=scheduled_national_role,
        centre_ids=scheduled_centres,
        permission="user.delete",
    ):
        _record_user_status_denied(
            db,
            current_user=current_user,
            target=target,
            body=body,
            reason="outside_centre_scope",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account status is outside your centre scope.",
        )
    if target.is_active == body.is_active:
        can_manage_password, can_manage_status = _user_mutation_capabilities(db, access, target)
        return _directory_item(
            target,
            can_manage_password=can_manage_password,
            can_manage_status=can_manage_status,
        )
    if not body.is_active:
        active_national_admin_ids = _national_admin_user_ids(
            db, permission_code=("user.delete", "role.assign"), non_expiring_only=False
        )
        non_expiring_admin_ids = _national_admin_user_ids(
            db, permission_code=("user.delete", "role.assign"), non_expiring_only=True
        )
        if target.id in active_national_admin_ids and not (non_expiring_admin_ids - {target.id}):
            _record_user_status_denied(
                db,
                current_user=current_user,
                target=target,
                body=body,
                reason="final_national_admin_blocked",
            )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot deactivate the final active national administrator.",
            )
        for centre_id in centre_ids:
            centre_admin_ids = _centre_user_write_user_ids(db, centre_id)
            if target.id not in centre_admin_ids:
                continue
            if centre_admin_ids - {target.id}:
                continue
            _record_user_status_denied(
                db,
                current_user=current_user,
                target=target,
                body=body,
                reason="final_centre_password_admin_blocked",
            )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Cannot deactivate the final password administrator for centre {centre_id}."
                ),
            )

    target.is_active = body.is_active
    target.updated_by = current_user.id
    target.updated_at = utc_now()
    db.add(target)
    audit_scope_is_national = has_national_role or scheduled_national_role
    audit_centres = centre_ids | scheduled_centres
    audit_centre_ids = (
        [None] if audit_scope_is_national or not audit_centres else sorted(audit_centres)
    )
    for audit_centre_id in audit_centre_ids:
        audit_service.record_registered(
            db,
            action="user.activate" if body.is_active else "user.deactivate",
            entity_type="user",
            entity_id=target.id,
            actor_id=current_user.id,
            centre_id=audit_centre_id,
            field="is_active",
            old_value=not body.is_active,
            new_value=body.is_active,
            reason=body.reason,
        )
    if not body.is_active:
        local_auth.revoke_all_user_sessions(db, target)
    else:
        db.commit()
    can_manage_password, can_manage_status = _user_mutation_capabilities(db, access, target)
    return _directory_item(
        target,
        can_manage_password=can_manage_password,
        can_manage_status=can_manage_status,
    )


# ---------------------------------------------------------------------------
# GET /users/me — authenticated-only
# ---------------------------------------------------------------------------


@router.get("/me", response_model=MeResponse)
def get_me(*, db: SessionDep, current_user: CurrentUser, access: CurrentAccess) -> MeResponse:
    """The current user with their roles, effective permissions and centre scope."""
    try:
        site_centre_id: str | None = database_centre_id(db)
    except DatabaseCentreNotConfigured:
        site_centre_id = None
    return MeResponse(
        id=current_user.id,
        username=current_user.username,
        email=current_user.email,
        first_name=current_user.first_name,
        last_name=current_user.last_name,
        is_active=current_user.is_active,
        roles=list(access.role_names),
        role_labels={
            role.name: role_label(role)
            for role in db.exec(select(Role).where(Role.name.in_(access.role_names))).all()
        },
        permissions=sorted(access.all_permissions),
        national_permissions=sorted(access.national_permissions),
        permissions_by_centre={
            centre_id: sorted(access.permissions_for(centre_id)) for centre_id in access.centre_ids
        },
        centre_ids=sorted(access.centre_ids),
        is_national=access.is_national,
        database_centre_id=site_centre_id,
        database_centre_timezone=database_time_zone(db).key,
    )


# ---------------------------------------------------------------------------
# GET /users — {id, name} picker
# ---------------------------------------------------------------------------


@router.get(
    "",
    response_model=list[UserRef],
    # The {id, name} picker drives caller/assignee selection in the waitlist and
    # rotation flows, so anyone who can write those (or read users) may load it.
    dependencies=[
        Depends(require_permission("user.read", "user.write", "waitlist.write", "rotation.write"))
    ],
)
def list_users(
    *,
    db: SessionDep,
    access: CurrentAccess,
    response: Response,
    query: UserPickerQuery = Depends(),
) -> list[UserRef]:
    """Active users as {id, name} — for caller / assignee pickers.

    name = first+last, falling back to username when no name is recorded.
    """
    statement = select(User).where(User.is_active == True)  # noqa: E712
    picker_permissions = ("user.read", "user.write", "waitlist.write", "rotation.write")
    picker_has_global_scope = any(
        permission in access.permissions_for(None) for permission in picker_permissions
    )
    if query.centre_id is not None:
        if not access.can_access_centre(query.centre_id) or not any(
            permission in access.permissions_for(query.centre_id)
            for permission in picker_permissions
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have picker access to this centre.",
            )
        picker_centre_ids = {query.centre_id}
    elif not picker_has_global_scope:
        picker_centre_ids = {
            centre_id
            for centre_id in access.centre_ids
            if any(
                permission in access.permissions_for(centre_id) for permission in picker_permissions
            )
        }
        if not picker_centre_ids:
            return []
    else:
        picker_centre_ids = set()

    picker_centre_ids = _expand_centre_scope(db, picker_centre_ids)
    now = utc_now()
    scoped_user_statement = (
        select(UserCentreRole.user_id)
        .join(Role, Role.id == UserCentreRole.role_id)
        .join(RolePermission, RolePermission.role_id == Role.id)
        .join(Permission, Permission.id == RolePermission.permission_id)
        .where(
            Role.is_active == True,  # noqa: E712
            Permission.code == "waitlist.write",
            UserCentreRole.revoked_at.is_(None),
            UserCentreRole.valid_from <= now,
            or_(UserCentreRole.expires_at.is_(None), UserCentreRole.expires_at > now),
        )
    )
    if query.centre_id is not None or not picker_has_global_scope:
        scoped_user_statement = scoped_user_statement.where(
            or_(
                UserCentreRole.centre_id.in_(picker_centre_ids),
                and_(UserCentreRole.centre_id.is_(None), Role.is_national == True),  # noqa: E712
            )
        )
    statement = statement.where(User.id.in_(scoped_user_statement.distinct()))
    users = db.exec(
        statement.order_by(*_user_name_order()).offset(query.offset).limit(query.limit + 1)
    ).all()
    has_next = len(users) > query.limit and query.offset + query.limit <= MAX_USER_PICKER_OFFSET
    response.headers["X-Has-Next"] = str(has_next).lower()
    if has_next:
        response.headers["X-Next-Offset"] = str(query.offset + query.limit)
    users = users[: query.limit]
    refs = [_user_ref(user) for user in users]
    return refs


@router.get(
    "/directory",
    response_model=list[UserDirectoryItem],
    dependencies=[Depends(require_permission("user.read", "user.write", "user.delete"))],
)
def list_user_directory(
    *, db: SessionDep, access: CurrentAccess, query: UserDirectoryQuery = Depends()
) -> list[UserDirectoryItem]:
    """Return account details for administrators managing local identities."""
    statement = select(User)
    search = query.search.strip() if query.search else ""
    if search:
        term = f"%{search}%"
        statement = statement.where(
            or_(
                User.username.ilike(term),
                User.email.ilike(term),
                User.first_name.ilike(term),
                User.last_name.ilike(term),
            )
        )
    directory_has_global_scope = any(
        permission in access.permissions_for(None)
        for permission in ("user.read", "user.write", "user.delete")
    )
    if not directory_has_global_scope:
        directory_centre_ids = {
            centre_id
            for centre_id in access.centre_ids
            if any(
                permission in access.permissions_for(centre_id)
                for permission in ("user.read", "user.write", "user.delete")
            )
        }
        if not directory_centre_ids:
            return []
        now = utc_now()
        scoped_user_ids = (
            select(UserCentreRole.user_id)
            .join(Role, Role.id == UserCentreRole.role_id)
            .where(
                UserCentreRole.centre_id.in_(directory_centre_ids),
                Role.is_active == True,  # noqa: E712
                UserCentreRole.revoked_at.is_(None),
                or_(UserCentreRole.expires_at.is_(None), UserCentreRole.expires_at > now),
            )
            .distinct()
            .subquery()
        )
        statement = statement.where(User.id.in_(select(scoped_user_ids.c.user_id)))
    users = db.exec(
        statement.order_by(*_user_name_order()).offset(query.offset).limit(query.limit)
    ).all()
    capability_map = _user_mutation_capability_map(db, access, [user.id for user in users])
    items = []
    for user in users:
        can_manage_password, can_manage_status = capability_map[user.id]
        items.append(
            _directory_item(
                user,
                can_manage_password=can_manage_password,
                can_manage_status=can_manage_status,
            )
        )
    return items


@router.get(
    "/provisioning-centres",
    response_model=list[UserProvisioningCentre],
    dependencies=[Depends(require_permission("user.write"))],
)
def list_user_provisioning_centres(
    *, db: SessionDep, access: CurrentAccess, query: UserProvisioningCentreQuery = Depends()
) -> list[UserProvisioningCentre]:
    statement = select(Centre).where(Centre.is_active == True)  # noqa: E712
    search = query.search.strip() if query.search else ""
    if search:
        term = f"%{search}%"
        statement = statement.where(or_(Centre.name.ilike(term), Centre.code.ilike(term)))
    if "user.write" not in access.permissions_for(None):
        centre_ids = [
            centre_id
            for centre_id in access.centre_ids
            if "user.write" in access.permissions_for(centre_id)
        ]
        if not centre_ids:
            return []
        statement = statement.where(Centre.id.in_(centre_ids))
    centre_rows = db.exec(statement.order_by(Centre.name).limit(501)).all()
    if len(centre_rows) > 500:
        centre_rows = centre_rows[:500]
    return [UserProvisioningCentre(id=centre.id, name=centre.name) for centre in centre_rows]


def _role_assignable_centre_ids(access: CurrentAccess) -> list[str] | None:
    if "role.assign" in access.permissions_for(None):
        return None
    permitted = {
        centre_id
        for centre_id in access.centre_ids
        if "role.assign" in access.permissions_for(centre_id)
    }
    return sorted(permitted)


def _permission_centre_ids(access: CurrentAccess, permission: str) -> list[str] | None:
    if permission in access.permissions_for(None):
        return None
    return [
        centre_id
        for centre_id in access.centre_ids
        if permission in access.permissions_for(centre_id)
    ]


def _record_role_grant_denied(
    db: SessionDep,
    *,
    current_user: CurrentUser,
    target_user_id: str,
    role: Role,
    centre_id: str | None,
    reason: str,
    audit_reason: str,
) -> None:
    audit_service.record_audit(
        db,
        entity_type="user",
        entity_id=target_user_id,
        action="user.role_grant.denied",
        actor_id=current_user.id,
        field="role_assignment",
        old_value={"role": role.name, "role_id": role.id, "centre_id": centre_id},
        new_value={"decision": "denied", "reason_code": reason},
        centre_id=centre_id,
        reason=audit_reason,
    )
    db.commit()


def _record_role_revoke_denied(
    db: SessionDep,
    *,
    current_user: CurrentUser,
    target_user_id: str,
    assignment: UserCentreRole,
    role: Role | None,
    centre_id: str | None,
    reason: str,
    audit_reason: str,
) -> None:
    audit_service.record_audit(
        db,
        entity_type="user",
        entity_id=target_user_id,
        action="user.role_revoke.denied",
        actor_id=current_user.id,
        field="role_assignment",
        old_value={
            "assignment_id": assignment.id,
            "role": role.name if role else None,
            "role_id": assignment.role_id,
            "centre_id": assignment.centre_id,
        },
        new_value={"decision": "denied", "reason_code": reason},
        centre_id=centre_id,
        reason=audit_reason,
    )
    db.commit()


@router.get(
    "/role-assignees",
    response_model=list[RoleAssigneeRef],
    dependencies=[Depends(require_permission("role.assign"))],
)
def list_role_assignees(
    *, db: SessionDep, access: CurrentAccess, query: RoleAssigneeQuery = Depends()
) -> list[RoleAssigneeRef]:
    """Active users visible in exact role-assignment scope."""
    centre_ids = _role_assignable_centre_ids(access)
    statement = select(User).where(User.is_active == True)  # noqa: E712
    search = query.search.strip() if query.search else ""
    if search:
        term = f"%{search}%"
        statement = statement.where(
            or_(
                User.username.ilike(term),
                User.email.ilike(term),
                User.first_name.ilike(term),
                User.last_name.ilike(term),
            )
        )
    if centre_ids is not None:
        if not centre_ids:
            return []
        now = utc_now()
        scoped_user_ids = (
            select(UserCentreRole.user_id)
            .join(Role, Role.id == UserCentreRole.role_id)
            .where(
                UserCentreRole.centre_id.in_(centre_ids),
                UserCentreRole.revoked_at.is_(None),
                Role.is_active == True,  # noqa: E712
                or_(UserCentreRole.expires_at.is_(None), UserCentreRole.expires_at > now),
            )
            .distinct()
            .subquery()
        )
        statement = statement.where(User.id.in_(select(scoped_user_ids.c.user_id)))
    users = db.exec(
        statement.order_by(*_user_name_order()).offset(query.offset).limit(query.limit)
    ).all()
    user_ids = [u.id for u in users]
    now = utc_now()
    role_rows = db.exec(
        select(UserCentreRole.user_id, Role.label)
        .join(Role, Role.id == UserCentreRole.role_id)
        .where(
            UserCentreRole.user_id.in_(user_ids),
            UserCentreRole.revoked_at.is_(None),
            Role.is_active == True,  # noqa: E712
            or_(UserCentreRole.expires_at.is_(None), UserCentreRole.expires_at > now),
        )
        .order_by(Role.label)
    ).all()
    labels_by_user: dict[str, list[str]] = {}
    for uid, label in role_rows:
        labels_by_user.setdefault(uid, []).append(label)
    refs = [
        RoleAssigneeRef(
            id=u.id,
            name=" ".join(p for p in (u.first_name, u.last_name) if p).strip() or u.username,
            username=u.username,
            role_labels=labels_by_user.get(u.id, []),
        )
        for u in users
    ]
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
    response_model=list[UserRoleAssignment] | UserRoleAssignmentPage,
    dependencies=[Depends(require_permission("role.read", "role.assign"))],
)
def get_user_roles(
    *,
    db: SessionDep,
    access: CurrentAccess,
    user_id: str,
    query: UserRoleHistoryQuery = Depends(),
) -> list[UserRoleAssignment] | UserRoleAssignmentPage:
    """List a user's role assignments (enriched with role + centre names)."""
    if db.get(User, user_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    legacy_response = not query.include_scheduled and query.limit is None and query.offset is None
    limit = query.limit or 200
    offset = query.offset or 0
    if query.include_scheduled and "role.assign" not in access.all_permissions:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Scheduled assignments require role.assign.",
        )
    statement = (
        select(UserCentreRole)
        .join(Role, Role.id == UserCentreRole.role_id)
        .where(
            UserCentreRole.user_id == user_id,
            UserCentreRole.revoked_at.is_(None),
            Role.is_active == True,  # noqa: E712
        )
    )
    now = utc_now()
    if query.include_scheduled:
        statement = statement.where(
            or_(UserCentreRole.expires_at.is_(None), UserCentreRole.expires_at > now)
        )
    else:
        statement = statement.where(
            UserCentreRole.valid_from <= now,
            or_(UserCentreRole.expires_at.is_(None), UserCentreRole.expires_at > now),
        )
    if query.include_scheduled:
        assignable_centres = _role_assignable_centre_ids(access)
        if assignable_centres is not None:
            if not assignable_centres:
                if legacy_response:
                    return []
                return UserRoleAssignmentPage(
                    items=[], total=0, limit=limit, offset=offset, has_next=False
                )
            statement = statement.where(
                Role.is_national == False,  # noqa: E712
                UserCentreRole.centre_id.in_(assignable_centres),
            )
    else:
        visible_centres: set[str] = set()
        has_global_scope = False
        for permission in ("role.assign", "role.read"):
            if permission not in access.all_permissions:
                continue
            permitted = _permission_centre_ids(access, permission)
            if permitted is None:
                has_global_scope = True
            else:
                visible_centres.update(permitted)
        if not has_global_scope:
            if not visible_centres:
                if legacy_response:
                    return []
                return UserRoleAssignmentPage(
                    items=[], total=0, limit=limit, offset=offset, has_next=False
                )
            statement = statement.where(
                Role.is_national == False,  # noqa: E712
                UserCentreRole.centre_id.in_(visible_centres),
            )
    if legacy_response:
        rows = db.exec(statement.order_by(UserCentreRole.valid_from, UserCentreRole.id)).all()
        return [_assignment_view(db, row) for row in rows]
    total = db.exec(select(func.count()).select_from(statement.subquery())).one()
    rows = db.exec(
        statement.order_by(UserCentreRole.valid_from, UserCentreRole.id).offset(offset).limit(limit)
    ).all()
    return UserRoleAssignmentPage(
        items=[_assignment_view(db, row) for row in rows],
        total=int(total),
        limit=limit,
        offset=offset,
        has_next=(offset + len(rows) < total and offset + limit <= 100_000),
    )


@router.post(
    "/{user_id}/roles",
    response_model=UserRoleAssignment,
    status_code=status.HTTP_201_CREATED,
)
def assign_role(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    auth_session: CurrentAuthSession,
    user_id: str,
    body: RoleAssignmentCreate,
) -> UserRoleAssignment:
    """Assign a role to a user, optionally scoped to a centre and time-boxed.

    A national assigner may grant any role in any centre. A centre-scoped
    assigner (CENTRE_ADMIN) may only grant **non-national** roles within a
    centre they themselves hold.
    """
    try:
        require_privileged_permission("role.assign")(access, auth_session)
    except HTTPException:
        _record_privileged_denied(
            db,
            current_user=current_user,
            entity_id=user_id,
            action="user.role_grant.denied",
            reason="privileged_assurance",
            audit_reason=body.reason,
        )
        raise
    lock_national_admin_guard(db)
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    _lock_user_scope(db, target)

    if body.role_id:
        role = db.exec(select(Role).where(Role.id == body.role_id).with_for_update()).first()
    elif body.role_name:
        role = db.exec(select(Role).where(Role.name == body.role_name).with_for_update()).first()
    else:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Provide role_id or role_name.",
        )
    if role is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Role not found")
    if current_user.id == user_id:
        _record_role_grant_denied(
            db,
            current_user=current_user,
            target_user_id=user_id,
            role=role,
            centre_id=(
                body.centre_id
                if body.centre_id is None or access.can_access_centre(body.centre_id)
                else None
            ),
            reason="self_assign_blocked",
            audit_reason=body.reason,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot assign roles to your own account. Ask another administrator.",
        )
    if not target.is_active:
        _record_role_grant_denied(
            db,
            current_user=current_user,
            target_user_id=user_id,
            role=role,
            centre_id=(
                body.centre_id
                if body.centre_id is None or access.can_access_centre(body.centre_id)
                else None
            ),
            reason="target_inactive",
            audit_reason=body.reason,
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Reactivate this account before assigning access.",
        )
    if body.role_version is not None and body.role_version != role.version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This role changed elsewhere. Reload it before assigning.",
        )
    if not role.is_active:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Role is archived.")
    if not role.is_system and not role.is_national and role.owner_centre_id is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This custom role has no owning centre and cannot be assigned.",
        )
    if role.is_national and body.centre_id is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="National roles apply to all centres and cannot select a centre.",
        )
    if not role.is_national and body.centre_id is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Choose a centre for this role.",
        )
    if body.centre_id is not None:
        centre = db.get(Centre, body.centre_id)
        if centre is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Centre not found.")
        if not centre.is_active:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Centre is inactive.")
    if role.owner_centre_id is not None and body.centre_id != role.owner_centre_id:
        _record_role_grant_denied(
            db,
            current_user=current_user,
            target_user_id=user_id,
            role=role,
            centre_id=(
                body.centre_id
                if body.centre_id is None or access.can_access_centre(body.centre_id)
                else None
            ),
            reason="role_owner_scope",
            audit_reason=body.reason,
        )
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
        _record_role_grant_denied(
            db,
            current_user=current_user,
            target_user_id=user_id,
            role=role,
            centre_id=(
                body.centre_id
                if body.centre_id is not None and access.can_access_centre(body.centre_id)
                else None
            ),
            reason="missing_role_assign_permission",
            audit_reason=body.reason,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Requires permission in this assignment scope: role.assign",
        )
    if not role.is_national:
        assert_centre_access(access, body.centre_id)
    if "role.assign" not in access.permissions_for(None):
        now = utc_now()
        future_assignments = db.exec(
            select(UserCentreRole, Role)
            .join(Role, Role.id == UserCentreRole.role_id)
            .where(
                UserCentreRole.user_id == user_id,
                UserCentreRole.revoked_at.is_(None),
                UserCentreRole.valid_from > now,
                Role.is_active == True,  # noqa: E712
            )
        ).all()
        future_outside_scope = any(
            role_row.is_national
            or (
                assignment.centre_id is not None
                and not access.can_access_centre(assignment.centre_id)
            )
            for assignment, role_row in future_assignments
        )
        if future_outside_scope:
            _record_role_grant_denied(
                db,
                current_user=current_user,
                target_user_id=user_id,
                role=role,
                centre_id=body.centre_id,
                reason="future_target_outside_scope",
                audit_reason=body.reason,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Target has scheduled access outside your centre scope.",
            )
        target_assignments = db.exec(
            select(UserCentreRole, Role)
            .join(Role, Role.id == UserCentreRole.role_id)
            .where(
                UserCentreRole.user_id == user_id,
                UserCentreRole.revoked_at.is_(None),
                UserCentreRole.valid_from <= now,
                or_(UserCentreRole.expires_at.is_(None), UserCentreRole.expires_at > now),
                Role.is_active == True,  # noqa: E712
            )
        ).all()
        target_outside_scope = any(
            role_row.is_national
            or (
                assignment.centre_id is not None
                and not access.can_access_centre(assignment.centre_id)
            )
            for assignment, role_row in target_assignments
        )
        target_has_national_scope = any(role_row.is_national for _, role_row in target_assignments)
        if target_outside_scope:
            _record_role_grant_denied(
                db,
                current_user=current_user,
                target_user_id=user_id,
                role=role,
                centre_id=body.centre_id,
                reason=(
                    "target_national_scope" if target_has_national_scope else "target_outside_scope"
                ),
                audit_reason=body.reason,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Target user is outside your assignment scope.",
            )

    assignment_now = utc_now()
    valid_from = as_utc(body.valid_from) if body.valid_from is not None else assignment_now
    expires_at = as_utc(body.expires_at) if body.expires_at is not None else None
    if valid_from < assignment_now:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="valid_from cannot be in the past.",
        )
    if expires_at is not None and expires_at <= valid_from:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="expires_at must be later than valid_from.",
        )
    if expires_at is not None and expires_at - valid_from > timedelta(days=90):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Temporary role assignments cannot exceed 90 days.",
        )
    if (
        role.is_national
        and expires_at is not None
        and set(role_permission_codes(db, role.id)).intersection({"user.delete", "role.assign"})
    ):
        non_expiring_admins = _national_admin_user_ids(
            db, permission_code=("user.delete", "role.assign"), non_expiring_only=True
        )
        if not non_expiring_admins:
            _record_role_grant_denied(
                db,
                current_user=current_user,
                target_user_id=user_id,
                role=role,
                centre_id=None,
                reason="final_admin_expiring_blocked",
                audit_reason=body.reason,
            )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The final national administrator cannot receive expiring access.",
            )
    existing_query = select(UserCentreRole).where(
        UserCentreRole.user_id == user_id,
        UserCentreRole.role_id == role.id,
        UserCentreRole.centre_id == body.centre_id,
        or_(
            UserCentreRole.expires_at.is_(None),
            UserCentreRole.expires_at > valid_from,
        ),
        or_(
            UserCentreRole.revoked_at.is_(None),
            UserCentreRole.revoked_at > valid_from,
        ),
    )
    if expires_at is not None:
        existing_query = existing_query.where(UserCentreRole.valid_from < expires_at)
    existing = db.exec(existing_query).all()
    for row in existing:
        row_end = min(
            (value for value in (row.expires_at, row.revoked_at) if value is not None),
            default=None,
        )
        if row_end is not None and row.valid_from >= row_end:
            continue
        overlaps_end = row_end is None or valid_from < row_end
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
        _record_role_grant_denied(
            db,
            current_user=current_user,
            target_user_id=user_id,
            role=role,
            centre_id=body.centre_id,
            reason="permission_ceiling",
            audit_reason=body.reason,
        )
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
    except DBAPIError as exc:
        db.rollback()
        detail = str(exc).lower()
        if "overlap" in detail:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An overlapping active role placement already exists.",
            ) from exc
        if "locked" in detail or "busy" in detail:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Another role change is in progress. Try again.",
            ) from exc
        raise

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
        reason=body.reason,
    )

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if "overlap" in str(exc).lower():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An overlapping active role placement already exists.",
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A role assignment with this user, role and centre already exists.",
        ) from exc
    except DBAPIError as exc:
        db.rollback()
        detail = str(exc).lower()
        if "overlap" in detail:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An overlapping active role placement already exists.",
            ) from exc
        if "locked" in detail or "busy" in detail:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Another role change is in progress. Try again.",
            ) from exc
        raise
    db.refresh(assignment)
    return _assignment_view(db, assignment)


@router.delete(
    "/{user_id}/roles/{assignment_id}",
)
def revoke_role(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    auth_session: CurrentAuthSession,
    user_id: str,
    assignment_id: str,
    body: RoleRevokeRequest | None = None,
) -> dict:
    """Revoke a role assignment. Centre-scoped assigners are limited to their
    own centres' non-national assignments."""
    reason = body.reason if body else "Legacy role revocation request."
    try:
        require_privileged_permission("role.assign")(access, auth_session)
    except HTTPException:
        _record_privileged_denied(
            db,
            current_user=current_user,
            entity_id=user_id,
            action="user.role_revoke.denied",
            reason="privileged_assurance",
            audit_reason=reason,
        )
        raise
    lock_national_admin_guard(db)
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
    if current_user.id == user_id:
        _record_role_revoke_denied(
            db,
            current_user=current_user,
            target_user_id=user_id,
            assignment=assignment,
            role=role,
            centre_id=assignment.centre_id if assignment.centre_id else None,
            reason="self_revoke_blocked",
            audit_reason=reason,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot revoke your own access. Ask another administrator.",
        )
    assignment_scope = None if role is None or role.is_national else assignment.centre_id
    if "role.assign" not in access.permissions_for(assignment_scope):
        _record_role_revoke_denied(
            db,
            current_user=current_user,
            target_user_id=user_id,
            assignment=assignment,
            role=role,
            centre_id=(
                assignment.centre_id
                if assignment.centre_id is not None
                and access.can_access_centre(assignment.centre_id)
                else None
            ),
            reason="missing_role_assign_permission",
            audit_reason=reason,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Requires permission in this assignment scope: role.assign",
        )
    if role is not None and not role.is_national and assignment.centre_id is not None:
        if not access.can_access_centre(assignment.centre_id):
            _record_role_revoke_denied(
                db,
                current_user=current_user,
                target_user_id=user_id,
                assignment=assignment,
                role=role,
                centre_id=None,
                reason="target_outside_scope",
                audit_reason=reason,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Assignment is outside your centre scope.",
            )
    assignment_now = utc_now()
    assignment_is_effective = assignment.valid_from <= assignment_now and (
        assignment.expires_at is None or assignment.expires_at > assignment_now
    )
    if (
        role is not None
        and role.is_national
        and assignment_is_effective
        and set(role_permission_codes(db, role.id)).intersection({"user.delete", "role.assign"})
    ):
        active_admin_assignments = db.exec(
            select(UserCentreRole.id)
            .join(User, User.id == UserCentreRole.user_id)
            .join(Role, Role.id == UserCentreRole.role_id)
            .join(RolePermission, RolePermission.role_id == Role.id)
            .join(Permission, Permission.id == RolePermission.permission_id)
            .where(
                Role.is_national == True,  # noqa: E712
                Role.is_active == True,  # noqa: E712
                Permission.code.in_(("user.delete", "role.assign")),
                User.is_active == True,  # noqa: E712
                UserCentreRole.revoked_at.is_(None),
                UserCentreRole.valid_from <= assignment_now,
                UserCentreRole.expires_at.is_(None),
            )
            .with_for_update()
        ).all()
        if not any(admin_id != assignment.id for admin_id in active_admin_assignments):
            _record_role_revoke_denied(
                db,
                current_user=current_user,
                target_user_id=user_id,
                assignment=assignment,
                role=role,
                centre_id=None,
                reason="final_admin_blocked",
                audit_reason=reason,
            )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot revoke final active national administrator.",
            )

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
        reason=reason,
    )

    assignment.revoked_at = utc_now()
    assignment.revoked_by = current_user.id
    assignment.updated_by = current_user.id
    assignment.updated_at = utc_now()
    db.add(assignment)
    db.commit()
    return {"status": "revoked", "assignment_id": assignment_id}
