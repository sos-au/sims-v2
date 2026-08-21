"""Role catalogue and custom-role management endpoints."""

from __future__ import annotations

import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import Field, model_validator
from sqlalchemy import func
from sqlmodel import SQLModel, select

from app.api.deps import CurrentAccess, CurrentUser, SessionDep, require_permission
from app.core.time import utc_now
from app.models.base import new_uuid
from app.models.user import Permission, Role, UserCentreRole
from app.services import audit_service
from app.services.privileged_assurance import PRIVILEGED_PERMISSIONS
from app.services.role_management import (
    replace_role_permissions,
    role_label,
    role_permission_codes,
    validate_permission_ceiling,
)

router = APIRouter(prefix="/roles", tags=["roles"])


class PermissionCatalogueItem(SQLModel):
    code: str
    module: str
    description: Optional[str] = None
    requires_totp: bool = False


class RoleCatalogueItem(SQLModel):
    id: str
    name: str
    label: str
    description: Optional[str] = None
    is_system: bool
    is_active: bool
    is_default: bool
    is_national: bool
    version: int
    permission_codes: list[str]
    assigned_user_count: int
    can_edit: bool
    can_archive: bool


class RoleCatalogueResponse(SQLModel):
    roles: list[RoleCatalogueItem]
    permissions: list[PermissionCatalogueItem]
    can_assign: bool
    can_manage: bool


class RoleCreate(SQLModel):
    label: str = Field(min_length=2, max_length=120)
    description: str = Field(min_length=5, max_length=500)
    is_national: bool = False
    permission_codes: list[str] = Field(min_length=1, max_length=100)
    reason: str = Field(min_length=5, max_length=500)

    @model_validator(mode="after")
    def validate_label(self) -> "RoleCreate":
        self.label = self.label.strip()
        self.description = self.description.strip()
        self.reason = self.reason.strip()
        if not self.label or not self.description or not self.reason:
            raise ValueError("Role label, description and reason are required.")
        return self


class RoleUpdate(SQLModel):
    version: int = Field(ge=1)
    label: str = Field(min_length=2, max_length=120)
    description: str = Field(min_length=5, max_length=500)
    permission_codes: list[str] = Field(min_length=1, max_length=100)
    reason: str = Field(min_length=5, max_length=500)

    @model_validator(mode="after")
    def validate_text(self) -> "RoleUpdate":
        self.label = self.label.strip()
        self.description = self.description.strip()
        self.reason = self.reason.strip()
        if not self.label or not self.description or not self.reason:
            raise ValueError("Role label, description and reason are required.")
        return self


class RoleClone(SQLModel):
    label: str = Field(min_length=2, max_length=120)
    description: str = Field(min_length=5, max_length=500)
    reason: str = Field(min_length=5, max_length=500)


class RoleArchive(SQLModel):
    reason: str = Field(min_length=5, max_length=500)


def _role_view(db: SessionDep, role: Role, access: CurrentAccess) -> RoleCatalogueItem:
    assigned_user_count = db.exec(
        select(func.count(UserCentreRole.id)).where(
            UserCentreRole.role_id == role.id,
            UserCentreRole.revoked_at.is_(None),
        )
    ).one()
    can_edit = not role.is_system and "role.manage" in access.all_permissions
    if role.is_national and not access.is_national:
        can_edit = False
    return RoleCatalogueItem(
        id=role.id,
        name=role.name,
        label=role_label(role),
        description=role.description,
        is_system=role.is_system,
        is_active=role.is_active,
        is_default=role.is_default,
        is_national=role.is_national,
        version=role.version,
        permission_codes=role_permission_codes(db, role.id),
        assigned_user_count=int(assigned_user_count),
        can_edit=can_edit,
        can_archive=can_edit and role.is_active,
    )


@router.get(
    "/catalogue",
    response_model=RoleCatalogueResponse,
    dependencies=[Depends(require_permission("role.read", "role.assign", "role.manage"))],
)
def get_catalogue(*, db: SessionDep, access: CurrentAccess) -> RoleCatalogueResponse:
    roles = db.exec(select(Role).order_by(Role.is_system.desc(), Role.label, Role.name)).all()
    permissions = db.exec(select(Permission).order_by(Permission.module, Permission.code)).all()
    return RoleCatalogueResponse(
        roles=[_role_view(db, role, access) for role in roles if role.is_active],
        permissions=[
            PermissionCatalogueItem(
                code=permission.code,
                module=permission.module,
                description=permission.description,
                requires_totp=permission.code in PRIVILEGED_PERMISSIONS,
            )
            for permission in permissions
        ],
        can_assign="role.assign" in access.all_permissions,
        can_manage="role.manage" in access.all_permissions,
    )


def _ensure_unique_label(db: SessionDep, label: str, role_id: str | None = None) -> None:
    statement = select(Role).where(Role.label == label, Role.is_active == True)  # noqa: E712
    if role_id is not None:
        statement = statement.where(Role.id != role_id)
    if db.exec(statement).first() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A role with this name already exists.",
        )


def _get_custom_role(db: SessionDep, role_id: str) -> Role:
    role = db.get(Role, role_id)
    if role is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Role not found.")
    if role.is_system:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Built-in roles cannot be changed. Clone this role instead.",
        )
    if not role.is_active:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="Role is archived.")
    return role


@router.post(
    "",
    response_model=RoleCatalogueItem,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("role.manage"))],
)
def create_role(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, body: RoleCreate
) -> RoleCatalogueItem:
    _ensure_unique_label(db, body.label)
    codes = validate_permission_ceiling(
        db, access, is_national=body.is_national, permission_codes=body.permission_codes
    )
    role = Role(
        name=f"CUSTOM_{new_uuid().replace('-', '').upper()}",
        label=body.label,
        description=body.description,
        is_national=body.is_national,
        is_system=False,
        is_active=True,
        created_by=current_user.id,
        updated_by=current_user.id,
    )
    db.add(role)
    db.flush()
    replace_role_permissions(db, role, codes)
    audit_service.record_registered(
        db,
        action="role.create",
        entity_type="role",
        entity_id=role.id,
        actor_id=current_user.id,
        field="permissions",
        new_value=json.dumps(codes),
        reason=body.reason,
    )
    db.commit()
    db.refresh(role)
    return _role_view(db, role, access)


@router.patch(
    "/{role_id}",
    response_model=RoleCatalogueItem,
    dependencies=[Depends(require_permission("role.manage"))],
)
def update_role(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    role_id: str,
    body: RoleUpdate,
) -> RoleCatalogueItem:
    role = _get_custom_role(db, role_id)
    if role.version != body.version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This role changed elsewhere. Reload it before saving.",
        )
    if role.is_national and not access.is_national:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Role is outside your scope."
        )
    _ensure_unique_label(db, body.label, role.id)
    codes = validate_permission_ceiling(
        db, access, is_national=role.is_national, permission_codes=body.permission_codes
    )
    old_codes = role_permission_codes(db, role.id)
    role.label = body.label
    role.description = body.description
    role.version += 1
    role.updated_by = current_user.id
    role.updated_at = utc_now()
    replace_role_permissions(db, role, codes)
    audit_service.record_registered(
        db,
        action="role.update",
        entity_type="role",
        entity_id=role.id,
        actor_id=current_user.id,
        field="permissions",
        old_value=json.dumps(old_codes),
        new_value=json.dumps(codes),
        reason=body.reason,
    )
    db.commit()
    db.refresh(role)
    return _role_view(db, role, access)


@router.post(
    "/{role_id}/clone",
    response_model=RoleCatalogueItem,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("role.manage"))],
)
def clone_role(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    role_id: str,
    body: RoleClone,
) -> RoleCatalogueItem:
    source = db.get(Role, role_id)
    if source is None or not source.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Role not found.")
    if source.is_national and not access.is_national:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Role is outside your scope."
        )
    _ensure_unique_label(db, body.label)
    codes = validate_permission_ceiling(
        db,
        access,
        is_national=source.is_national,
        permission_codes=role_permission_codes(db, source.id),
    )
    role = Role(
        name=f"CUSTOM_{new_uuid().replace('-', '').upper()}",
        label=body.label.strip(),
        description=body.description.strip(),
        is_national=source.is_national,
        is_system=False,
        created_by=current_user.id,
        updated_by=current_user.id,
    )
    db.add(role)
    db.flush()
    replace_role_permissions(db, role, codes)
    audit_service.record_registered(
        db,
        action="role.clone",
        entity_type="role",
        entity_id=role.id,
        actor_id=current_user.id,
        field="source_role",
        new_value=source.name,
        reason=body.reason,
    )
    db.commit()
    db.refresh(role)
    return _role_view(db, role, access)


@router.post(
    "/{role_id}/archive",
    response_model=RoleCatalogueItem,
    dependencies=[Depends(require_permission("role.manage"))],
)
def archive_role(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    role_id: str,
    body: RoleArchive,
) -> RoleCatalogueItem:
    role = _get_custom_role(db, role_id)
    if role.is_national and not access.is_national:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Role is outside your scope."
        )
    active_assignment = db.exec(
        select(UserCentreRole).where(
            UserCentreRole.role_id == role.id,
            UserCentreRole.revoked_at.is_(None),
        )
    ).first()
    if active_assignment is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Remove all active assignments before archiving this role.",
        )
    role.is_active = False
    role.version += 1
    role.updated_by = current_user.id
    audit_service.record_registered(
        db,
        action="role.archive",
        entity_type="role",
        entity_id=role.id,
        actor_id=current_user.id,
        field="is_active",
        old_value="true",
        new_value="false",
        reason=body.reason,
    )
    db.commit()
    db.refresh(role)
    return _role_view(db, role, access)
