"""User and role management endpoints.

POST   /users                            — provision local user
POST   /users/{id}/password              — admin-mediated password reset (privileged)
PATCH  /users/{id}/status                — activate or deactivate local user (privileged)
GET    /users/me                         — current user + roles + permissions + centres
GET    /users                            — {id, name} list for caller/assignee pickers
GET    /users/{id}/roles                 — a user's role assignments
POST   /users/{id}/roles                 — assign a role (gated role.assign)
POST   /users/{id}/role-grants           — give a role at many or all centres (gated role.assign)
DELETE /users/{id}/roles/{assignment_id} — revoke a role assignment (gated role.assign)
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import Field, field_validator
from sqlalchemy import and_, delete, func, or_
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlmodel import Session, SQLModel, select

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
from app.services.auth import EffectiveAccess
from app.services.card_messages import refusal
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
    all_centres: bool = False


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


MAX_BATCH_CENTRES = 100


class RoleGrantBatchCreate(SQLModel):
    role_id: str = Field(min_length=1, max_length=36)
    centre_ids: list[str] = Field(default_factory=list, max_length=MAX_BATCH_CENTRES)
    all_centres: bool = False
    valid_from: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    role_version: Optional[int] = Field(default=None, ge=1)
    reason: str = Field(min_length=5, max_length=500)

    @field_validator("centre_ids")
    @classmethod
    def validate_centre_ids(cls, value: list[str]) -> list[str]:
        unique = list(dict.fromkeys(value))
        if any(not centre_id or len(centre_id) > 36 for centre_id in unique):
            raise ValueError("Each centre id must have 1 to 36 characters.")
        return unique

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 5:
            raise ValueError("Assignment reason is required.")
        return value


class RoleGrantSkip(SQLModel):
    centre_id: Optional[str] = None
    centre_name: Optional[str] = None
    reason: str


class RoleGrantBatchResult(SQLModel):
    granted: list[UserRoleAssignment]
    skipped: list[RoleGrantSkip]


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
                UserCentreRole.all_centres == True,  # noqa: E712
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
            or_(
                Role.is_national == True,  # noqa: E712
                UserCentreRole.all_centres == True,  # noqa: E712
                Centre.is_active == True,  # noqa: E712
            ),
        )
    ).all()
    return (
        # An all-centres grant counts as national scope, so only national managers manage it.
        any(role.is_national or assignment.all_centres for assignment, role in assignments),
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
            or_(
                Role.is_national == True,  # noqa: E712
                UserCentreRole.all_centres == True,  # noqa: E712
                Centre.is_active == True,  # noqa: E712
            ),
        )
    ).all()
    return (
        # An all-centres grant counts as national scope, so only national managers manage it.
        any(role.is_national or assignment.all_centres for assignment, role in assignments),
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
            or_(
                Role.is_national == True,  # noqa: E712
                UserCentreRole.all_centres == True,  # noqa: E712
                Centre.is_active == True,  # noqa: E712
            ),
        )
    ).all()
    for assignment, role in rows:
        national_roles = scheduled_national if assignment.valid_from > now else active_national
        centre_scopes = scheduled_centres if assignment.valid_from > now else active_centres
        if role.is_national or assignment.all_centres:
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
    db.commit()
    return UserCreateResponse(
        id=user.id,
        username=user.username,
        email=user.email,
        default_role=None,
        default_role_scope=None,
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
                UserCentreRole.all_centres == True,  # noqa: E712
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
        all_centres=ucr.all_centres,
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


# ---------------------------------------------------------------------------
# Role grant checks shared by POST /roles and POST /role-grants
# ---------------------------------------------------------------------------

_OVERLAP_DETAIL = "An overlapping active role placement already exists."
_RELOAD_FIX = "Reload the page to see the current roles, then try again."
_NATIONAL_FIX = "Ask a national administrator to change this user's roles."
_HELD_EVERYWHERE = "this user already has this role at all centres"
_REVOKE_EVERYWHERE_FIX = "Revoke the all-centres grant first, then try again."

GrantWindow = tuple[datetime, Optional[datetime]]


class _GrantRefused(HTTPException):
    """A grant refusal. ``detail`` is the single-grant text; the batch route
    builds its what/why/fix message from ``reason`` and ``fix``."""

    def __init__(self, status_code: int, detail: str, *, reason: str, fix: str) -> None:
        super().__init__(status_code=status_code, detail=detail)
        self.reason = reason
        self.fix = fix


@dataclass(frozen=True)
class _GrantRequest:
    """The values every grant check needs, fixed for one request."""

    db: Session
    current_user: User
    access: EffectiveAccess
    target: User
    role: Role
    reason: str

    def deny(self, centre_id: str | None, reason_code: str) -> None:
        _record_role_grant_denied(
            self.db,
            current_user=self.current_user,
            target_user_id=self.target.id,
            role=self.role,
            centre_id=centre_id,
            reason=reason_code,
            audit_reason=self.reason,
        )


def _visible_centre(access: EffectiveAccess, centre_id: str | None) -> str | None:
    return centre_id if centre_id is None or access.can_access_centre(centre_id) else None


def _check_grant_target(
    req: _GrantRequest, centre_id: str | None, role_version: int | None
) -> None:
    if req.current_user.id == req.target.id:
        req.deny(_visible_centre(req.access, centre_id), "self_assign_blocked")
        raise _GrantRefused(
            status.HTTP_403_FORBIDDEN,
            "You cannot assign roles to your own account. Ask another administrator.",
            reason="you cannot give roles to your own account",
            fix="Ask another administrator to give this role.",
        )
    if not req.target.is_active:
        req.deny(_visible_centre(req.access, centre_id), "target_inactive")
        raise _GrantRefused(
            status.HTTP_409_CONFLICT,
            "Reactivate this account before assigning access.",
            reason="this account is inactive",
            fix="Reactivate the account, then try again.",
        )
    _check_grant_role(req.role, role_version)


def _check_grant_role(role: Role, role_version: int | None) -> None:
    if role_version is not None and role_version != role.version:
        raise _GrantRefused(
            status.HTTP_409_CONFLICT,
            "This role changed elsewhere. Reload it before assigning.",
            reason="the role changed after you opened it",
            fix="Reload the page, then try again.",
        )
    if not role.is_active:
        raise _GrantRefused(
            status.HTTP_409_CONFLICT,
            "Role is archived.",
            reason="the role is archived",
            fix="Choose an active role, then try again.",
        )
    if not role.is_system and not role.is_national and role.owner_centre_id is None:
        raise _GrantRefused(
            status.HTTP_409_CONFLICT,
            "This custom role has no owning centre and cannot be assigned.",
            reason="this custom role has no owning centre",
            fix="Ask a national administrator to give the role an owning centre first.",
        )


def _check_grant_shape(role: Role, centre_id: str | None, all_centres: bool) -> None:
    if role.is_national and centre_id is not None:
        raise _GrantRefused(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "National roles apply to all centres and cannot select a centre.",
            reason="a national role already applies at every centre",
            fix="Give the role without choosing centres.",
        )
    if all_centres and (role.is_national or centre_id is not None):
        raise _GrantRefused(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "An all-centres grant needs a centre role and no centre.",
            reason="an all-centres grant cannot use a national role or name a centre",
            fix="Choose all centres or a list of centres, then try again.",
        )
    if not role.is_national and centre_id is None and not all_centres:
        raise _GrantRefused(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Choose a centre for this role.",
            reason="no centre was chosen",
            fix="Choose at least one centre, then try again.",
        )


def _check_grant_centre(req: _GrantRequest, centre_id: str | None, all_centres: bool) -> None:
    _check_grant_shape(req.role, centre_id, all_centres)
    if centre_id is not None:
        centre = req.db.get(Centre, centre_id)
        if centre is None:
            raise _GrantRefused(
                status.HTTP_404_NOT_FOUND,
                "Centre not found.",
                reason="the centre no longer exists",
                fix="Reload the page, then choose the centres again.",
            )
        if not centre.is_active:
            raise _GrantRefused(
                status.HTTP_409_CONFLICT,
                "Centre is inactive.",
                reason="the centre is inactive",
                fix="Untick this centre, then try again.",
            )
    owner_id = req.role.owner_centre_id
    if owner_id is None or centre_id == owner_id:
        return
    req.deny(_visible_centre(req.access, centre_id), "role_owner_scope")
    owner_name = _centre_name(req.db, owner_id) or "its owning centre"
    raise _GrantRefused(
        status.HTTP_403_FORBIDDEN,
        "This role can only be used in its owning centre.",
        reason=f"this role belongs to {owner_name}, so it can only be given at {owner_name}",
        fix=f"Choose {owner_name} only, then try again.",
    )


def _check_assign_permission(req: _GrantRequest, centre_id: str | None, all_centres: bool) -> None:
    national_scope = req.role.is_national or all_centres
    if "role.assign" in req.access.permissions_for(None if national_scope else centre_id):
        if not national_scope:
            assert_centre_access(req.access, centre_id)
        return
    req.deny(_visible_centre(req.access, centre_id), "missing_role_assign_permission")
    if national_scope:
        why = "it needs permission to give roles at national level"
        fix = "Choose centres one by one, or ask a national administrator."
    else:
        why = "you cannot give roles at this centre"
        fix = "Untick this centre, or ask an administrator of this centre."
    raise _GrantRefused(
        status.HTTP_403_FORBIDDEN,
        "Requires permission in this assignment scope: role.assign",
        reason=why,
        fix=fix,
    )


def _target_grants(
    db: Session, user_id: str, now: datetime, *, scheduled: bool
) -> list[tuple[UserCentreRole, Role]]:
    statement = (
        select(UserCentreRole, Role)
        .join(Role, Role.id == UserCentreRole.role_id)
        .where(
            UserCentreRole.user_id == user_id,
            UserCentreRole.revoked_at.is_(None),
            Role.is_active == True,  # noqa: E712
        )
    )
    if scheduled:
        statement = statement.where(UserCentreRole.valid_from > now)
    else:
        statement = statement.where(
            UserCentreRole.valid_from <= now,
            or_(UserCentreRole.expires_at.is_(None), UserCentreRole.expires_at > now),
        )
    return list(db.exec(statement).all())


def _grant_outside_scope(access: EffectiveAccess, assignment: UserCentreRole, role: Role) -> bool:
    # An all-centres grant counts as national scope, so only national managers manage it.
    if role.is_national or assignment.all_centres:
        return True
    return assignment.centre_id is not None and not access.can_access_centre(assignment.centre_id)


def _check_target_scope(req: _GrantRequest, centre_id: str | None) -> None:
    if "role.assign" in req.access.permissions_for(None):
        return
    now = utc_now()
    scheduled = _target_grants(req.db, req.target.id, now, scheduled=True)
    if any(_grant_outside_scope(req.access, grant, row) for grant, row in scheduled):
        req.deny(centre_id, "future_target_outside_scope")
        raise _GrantRefused(
            status.HTTP_403_FORBIDDEN,
            "Target has scheduled access outside your centre scope.",
            reason="this user has scheduled access outside your centres",
            fix=_NATIONAL_FIX,
        )
    current = _target_grants(req.db, req.target.id, now, scheduled=False)
    if not any(_grant_outside_scope(req.access, grant, row) for grant, row in current):
        return
    national = any(row.is_national or grant.all_centres for grant, row in current)
    req.deny(centre_id, "target_national_scope" if national else "target_outside_scope")
    raise _GrantRefused(
        status.HTTP_403_FORBIDDEN,
        "Target user is outside your assignment scope.",
        reason="this user has access outside your centres",
        fix=_NATIONAL_FIX,
    )


def _grant_window(valid_from: datetime | None, expires_at: datetime | None) -> GrantWindow:
    now = utc_now()
    start = as_utc(valid_from) if valid_from is not None else now
    end = as_utc(expires_at) if expires_at is not None else None
    if start < now:
        raise _GrantRefused(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "valid_from cannot be in the past.",
            reason="the start date is in the past",
            fix="Choose a start date from today onwards, then try again.",
        )
    if end is not None and end <= start:
        raise _GrantRefused(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "expires_at must be later than valid_from.",
            reason="the end date is not after the start date",
            fix="Choose an end date after the start date, then try again.",
        )
    if end is not None and end - start > timedelta(days=90):
        raise _GrantRefused(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Temporary role assignments cannot exceed 90 days.",
            reason="a temporary role cannot last more than 90 days",
            fix="Choose an end date within 90 days of the start date, then try again.",
        )
    return start, end


def _check_final_admin_expiry(req: _GrantRequest, expires_at: datetime | None) -> None:
    if not req.role.is_national or expires_at is None:
        return
    codes = set(role_permission_codes(req.db, req.role.id))
    if not codes.intersection({"user.delete", "role.assign"}):
        return
    if _national_admin_user_ids(
        req.db, permission_code=("user.delete", "role.assign"), non_expiring_only=True
    ):
        return
    req.deny(None, "final_admin_expiring_blocked")
    raise _GrantRefused(
        status.HTTP_409_CONFLICT,
        "The final national administrator cannot receive expiring access.",
        reason="one national administrator must always hold access that does not end",
        fix="Remove the end date, then try again.",
    )


def _overlapping_grants(
    req: _GrantRequest, centre_id: str | None, window: GrantWindow
) -> list[UserCentreRole]:
    valid_from, expires_at = window
    # ``centre_id == None`` compiles to IS NULL, the same NULL rule as the overlap triggers.
    statement = select(UserCentreRole).where(
        UserCentreRole.user_id == req.target.id,
        UserCentreRole.role_id == req.role.id,
        UserCentreRole.centre_id == centre_id,
        or_(UserCentreRole.expires_at.is_(None), UserCentreRole.expires_at > valid_from),
        or_(UserCentreRole.revoked_at.is_(None), UserCentreRole.revoked_at > valid_from),
    )
    if expires_at is not None:
        statement = statement.where(UserCentreRole.valid_from < expires_at)
    overlapping: list[UserCentreRole] = []
    for row in req.db.exec(statement).all():
        row_end = min(
            (value for value in (row.expires_at, row.revoked_at) if value is not None),
            default=None,
        )
        if row_end is not None and row.valid_from >= row_end:
            continue
        overlaps_end = row_end is None or valid_from < row_end
        starts_before_end = expires_at is None or row.valid_from < expires_at
        if overlaps_end and starts_before_end:
            overlapping.append(row)
    return overlapping


def _check_grant_ceiling(req: _GrantRequest, centre_id: str | None, all_centres: bool) -> None:
    national_scope = req.role.is_national or all_centres
    ceiling = req.access.permissions_for(None if national_scope else centre_id)
    if not set(role_permission_codes(req.db, req.role.id)) - ceiling:
        return
    req.deny(centre_id, "permission_ceiling")
    raise _GrantRefused(
        status.HTTP_403_FORBIDDEN,
        "This role includes permissions outside your own access ceiling.",
        reason="this role includes permissions that you do not hold there yourself",
        fix="Ask an administrator who holds those permissions to give this role.",
    )


def _database_refusal(exc: DBAPIError) -> _GrantRefused | None:
    detail = str(exc).lower()
    if "overlap" in detail:
        return _GrantRefused(
            status.HTTP_409_CONFLICT,
            _OVERLAP_DETAIL,
            reason="this user already holds this role for some of these dates",
            fix=_RELOAD_FIX,
        )
    if "locked" in detail or "busy" in detail:
        return _GrantRefused(
            status.HTTP_409_CONFLICT,
            "Another role change is in progress. Try again.",
            reason="another role change is in progress",
            fix="Wait a moment, then try again.",
        )
    return None


def _insert_grant(
    req: _GrantRequest, centre_id: str | None, all_centres: bool, window: GrantWindow
) -> UserCentreRole:
    assignment = UserCentreRole(
        user_id=req.target.id,
        role_id=req.role.id,
        centre_id=centre_id,
        all_centres=all_centres,
        valid_from=window[0],
        expires_at=window[1],
        grant_source="ADMIN",
        granted_by=req.current_user.id,
    )
    req.db.add(assignment)
    try:
        req.db.flush()
    except IntegrityError as exc:
        req.db.rollback()
        raise _GrantRefused(
            status.HTTP_409_CONFLICT,
            "This role assignment could not be created.",
            reason="the database refused the new role assignment",
            fix=_RELOAD_FIX,
        ) from exc
    except DBAPIError as exc:
        req.db.rollback()
        refused = _database_refusal(exc)
        if refused is not None:
            raise refused from exc
        raise
    _record_grant(req, assignment)
    return assignment


def _record_grant(req: _GrantRequest, assignment: UserCentreRole) -> None:
    expires_at = assignment.expires_at
    audit_service.record_registered(
        req.db,
        action="user.role_grant",
        entity_type="user",
        entity_id=assignment.user_id,
        actor_id=req.current_user.id,
        centre_id=assignment.centre_id,
        field="role_assignment",
        new_value=json.dumps(
            {
                "assignment_id": assignment.id,
                "role": req.role.name,
                "role_version": req.role.version,
                "valid_from": assignment.valid_from.isoformat(),
                "expires_at": expires_at.isoformat() if expires_at else None,
                "grant_source": assignment.grant_source,
                "all_centres": assignment.all_centres,
            },
            sort_keys=True,
        ),
        subject_version=req.role.version,
        reason=req.reason,
    )


def _commit_grants(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if "overlap" in str(exc).lower():
            raise _GrantRefused(
                status.HTTP_409_CONFLICT,
                _OVERLAP_DETAIL,
                reason="this user already holds this role for some of these dates",
                fix=_RELOAD_FIX,
            ) from exc
        raise _GrantRefused(
            status.HTTP_409_CONFLICT,
            "A role assignment with this user, role and centre already exists.",
            reason="this user already holds this role there",
            fix=_RELOAD_FIX,
        ) from exc
    except DBAPIError as exc:
        db.rollback()
        refused = _database_refusal(exc)
        if refused is not None:
            raise refused from exc
        raise


def _grant_one(
    db: Session,
    *,
    current_user: User,
    access: EffectiveAccess,
    target: User,
    role: Role,
    centre_id: str | None,
    all_centres: bool,
    valid_from: datetime | None,
    expires_at: datetime | None,
    reason: str,
    grant_source: str = "ADMIN",
) -> UserCentreRole:
    """Check and insert one grant; the caller commits.

    The check order is the order the single-grant route has always used, so a
    request with several problems still gets the same first refusal.
    """
    req = _GrantRequest(db, current_user, access, target, role, reason)
    _check_grant_centre(req, centre_id, all_centres)
    if grant_source != "ADMIN":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Role assignments created through this endpoint must use ADMIN source.",
        )
    _check_assign_permission(req, centre_id, all_centres)
    _check_target_scope(req, centre_id)
    window = _grant_window(valid_from, expires_at)
    _check_final_admin_expiry(req, window[1])
    if _overlapping_grants(req, centre_id, window):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_OVERLAP_DETAIL)
    if centre_id is not None and _held_at_all_centres(req, window):
        raise _GrantRefused(
            status.HTTP_409_CONFLICT,
            refusal(_grant_action(db, role, centre_id), _HELD_EVERYWHERE, _REVOKE_EVERYWHERE_FIX),
            reason=_HELD_EVERYWHERE,
            fix=_REVOKE_EVERYWHERE_FIX,
        )
    _check_grant_ceiling(req, centre_id, all_centres)
    return _insert_grant(req, centre_id, all_centres, window)


def _held_at_all_centres(req: _GrantRequest, window: GrantWindow) -> bool:
    """An all-centres grant of the role overlapping the window already covers every centre."""
    return any(row.all_centres for row in _overlapping_grants(req, None, window))


# ---------------------------------------------------------------------------
# Batch grants: several centres or all centres in one transaction
# ---------------------------------------------------------------------------


def _centre_name(db: Session, centre_id: str | None) -> str | None:
    if centre_id is None:
        return None
    centre = db.get(Centre, centre_id)
    return centre.name if centre is not None else None


def _grant_action(db: Session, role: Role, centre_id: str | None) -> str:
    label = role_label(role)
    if role.is_national:
        return f'Giving "{label}"'
    if centre_id is None:
        return f'Giving "{label}" at all centres'
    return f'Giving "{label}" at {_centre_name(db, centre_id) or "this centre"}'


def _batch_refusal(exc: _GrantRefused, action: str) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=refusal(action, exc.reason, exc.fix))


def _batch_scopes(role: Role, body: RoleGrantBatchCreate) -> list[str | None]:
    """One scope per grant: ``None`` is national, or all centres for a centre role."""
    if role.is_national:
        if body.centre_ids or body.all_centres:
            raise _GrantRefused(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "National roles apply to all centres and cannot select a centre.",
                reason="a national role already applies at every centre",
                fix="Give the role without choosing centres.",
            )
        return [None]
    if body.all_centres and body.centre_ids:
        raise _GrantRefused(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Choose all centres or a list of centres, not both.",
            reason="all centres and a list of centres were both chosen",
            fix="Choose all centres or a list of centres, then try again.",
        )
    if not body.all_centres and not body.centre_ids:
        raise _GrantRefused(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Choose a centre for this role.",
            reason="no centre was chosen",
            fix="Choose at least one centre, then try again.",
        )
    return [None] if body.all_centres else list(body.centre_ids)


def _held_skip(
    req: _GrantRequest, centre_id: str | None, all_centres: bool, window: GrantWindow
) -> RoleGrantSkip | None:
    """A skip when the user already holds the role in this scope during the window."""
    held = _overlapping_grants(req, centre_id, window)
    if all_centres and any(not row.all_centres for row in held):
        # Same user, role and NULL centre: the overlap trigger would refuse the insert.
        raise _GrantRefused(
            status.HTTP_409_CONFLICT,
            _OVERLAP_DETAIL,
            reason="this user already has this role with no centre, which gives no access",
            fix="Revoke the grant with no centre first, then try again.",
        )
    if held:
        return _skip(req.db, centre_id, at_all_centres=all_centres)
    if centre_id is not None and _held_at_all_centres(req, window):
        return _skip(req.db, centre_id, at_all_centres=True)
    return None


def _skip(db: Session, centre_id: str | None, *, at_all_centres: bool) -> RoleGrantSkip:
    name = _centre_name(db, centre_id)
    if at_all_centres:
        where = " at all centres"
    elif name is not None:
        where = f" at {name}"
    else:
        where = ""
    return RoleGrantSkip(
        centre_id=centre_id,
        centre_name=name,
        reason=f"Already held{where} for some or all of these dates.",
    )


def _plan_scope(
    req: _GrantRequest, centre_id: str | None, window: GrantWindow
) -> RoleGrantSkip | None:
    """The single-grant checks for one scope, except that a held role is skipped."""
    all_centres = centre_id is None and not req.role.is_national
    _check_grant_centre(req, centre_id, all_centres)
    _check_assign_permission(req, centre_id, all_centres)
    _check_final_admin_expiry(req, window[1])
    skip = _held_skip(req, centre_id, all_centres, window)
    if skip is None:
        _check_grant_ceiling(req, centre_id, all_centres)
    return skip


def _plan_batch(
    req: _GrantRequest, scopes: list[str | None], window: GrantWindow
) -> tuple[list[str | None], list[RoleGrantSkip]]:
    # Check every scope before any insert: a refusal audit commits, and that
    # commit must not carry grants already added for earlier centres.
    planned: list[str | None] = []
    skipped: list[RoleGrantSkip] = []
    for centre_id in scopes:
        try:
            skip = _plan_scope(req, centre_id, window)
        except _GrantRefused as exc:
            raise _batch_refusal(exc, _grant_action(req.db, req.role, centre_id)) from exc
        if skip is None:
            planned.append(centre_id)
        else:
            skipped.append(skip)
    return planned, skipped


def _write_batch(
    req: _GrantRequest, planned: list[str | None], window: GrantWindow
) -> list[UserCentreRole]:
    granted: list[UserCentreRole] = []
    for centre_id in planned:
        all_centres = centre_id is None and not req.role.is_national
        try:
            granted.append(_insert_grant(req, centre_id, all_centres, window))
        except _GrantRefused as exc:
            raise _batch_refusal(exc, _grant_action(req.db, req.role, centre_id)) from exc
    try:
        _commit_grants(req.db)
    except _GrantRefused as exc:
        raise _batch_refusal(exc, f'Giving "{role_label(req.role)}"') from exc
    return granted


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
    role = _assignment_role(db, body)
    req = _GrantRequest(db, current_user, access, target, role, body.reason)
    _check_grant_target(req, body.centre_id, body.role_version)
    assignment = _grant_one(
        db,
        current_user=current_user,
        access=access,
        target=target,
        role=role,
        centre_id=body.centre_id,
        all_centres=False,
        valid_from=body.valid_from,
        expires_at=body.expires_at,
        reason=body.reason,
        grant_source=body.grant_source,
    )
    _commit_grants(db)
    db.refresh(assignment)
    return _assignment_view(db, assignment)


def _assignment_role(db: Session, body: RoleAssignmentCreate) -> Role:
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
    return role


@router.post(
    "/{user_id}/role-grants",
    response_model=RoleGrantBatchResult,
    status_code=status.HTTP_201_CREATED,
)
def grant_roles(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    auth_session: CurrentAuthSession,
    user_id: str,
    body: RoleGrantBatchCreate,
) -> RoleGrantBatchResult:
    """Give one role at several centres, or at all centres, in one transaction.

    Centres where the user already holds the role are skipped and listed. Any
    other refusal writes no grant and names the centre.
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
    role = db.exec(select(Role).where(Role.id == body.role_id).with_for_update()).first()
    if target is None or role is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=refusal(
                "Giving the role",
                "the user or the role no longer exists",
                "Reload the page, then try again.",
            ),
        )
    _lock_user_scope(db, target)
    return _grant_batch(_GrantRequest(db, current_user, access, target, role, body.reason), body)


def _grant_batch(req: _GrantRequest, body: RoleGrantBatchCreate) -> RoleGrantBatchResult:
    try:
        _check_grant_target(req, None, body.role_version)
        scopes = _batch_scopes(req.role, body)
        window = _grant_window(body.valid_from, body.expires_at)
        _check_target_scope(req, None)
    except _GrantRefused as exc:
        raise _batch_refusal(exc, f'Giving "{role_label(req.role)}"') from exc
    planned, skipped = _plan_batch(req, scopes, window)
    granted = _write_batch(req, planned, window)
    for row in granted:
        req.db.refresh(row)
    return RoleGrantBatchResult(
        granted=[_assignment_view(req.db, row) for row in granted], skipped=skipped
    )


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
