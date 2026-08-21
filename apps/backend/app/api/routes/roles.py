"""Role catalogue and custom-role management endpoints."""

from __future__ import annotations

import base64
import hashlib
import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import Field, model_validator
from sqlalchemy import func, or_, update
from sqlalchemy.exc import IntegrityError
from sqlmodel import SQLModel, select

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    require_permission,
    require_privileged_permission,
)
from app.core.time import utc_now
from app.models.base import new_uuid
from app.models.centre import Centre
from app.models.role_enum import PERMISSIONS
from app.models.user import Permission, Role, UserCentreRole
from app.services import audit_service
from app.services.privileged_assurance import PRIVILEGED_PERMISSIONS
from app.services.role_management import (
    replace_role_permissions,
    require_role_permission,
    role_label,
    role_label_key,
    role_permission_codes,
    validate_permission_ceiling,
    validate_role_scope,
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
    owner_centre_id: Optional[str] = None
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
    owner_centre_id: Optional[str] = None

    @model_validator(mode="after")
    def validate_label(self) -> "RoleCreate":
        self.label = self.label.strip()
        self.description = self.description.strip()
        self.reason = self.reason.strip()
        if len(self.label) < 2 or len(self.description) < 5 or len(self.reason) < 5:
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
        if len(self.label) < 2 or len(self.description) < 5 or len(self.reason) < 5:
            raise ValueError("Role label, description and reason are required.")
        return self


class RoleClone(SQLModel):
    label: str = Field(min_length=2, max_length=120)
    description: str = Field(min_length=5, max_length=500)
    reason: str = Field(min_length=5, max_length=500)
    owner_centre_id: Optional[str] = None

    @model_validator(mode="after")
    def validate_text(self) -> "RoleClone":
        self.label = self.label.strip()
        self.description = self.description.strip()
        self.reason = self.reason.strip()
        if len(self.label) < 2 or len(self.description) < 5 or len(self.reason) < 5:
            raise ValueError("Role label, description and reason are required.")
        return self


class RoleArchive(SQLModel):
    reason: str = Field(min_length=5, max_length=500)

    @model_validator(mode="after")
    def validate_reason(self) -> "RoleArchive":
        self.reason = self.reason.strip()
        if len(self.reason) < 5:
            raise ValueError("Archive reason is required.")
        return self


def _role_view(db: SessionDep, role: Role, access: CurrentAccess) -> RoleCatalogueItem:
    now = utc_now()
    assignment_filters = [
        UserCentreRole.role_id == role.id,
        UserCentreRole.revoked_at.is_(None),
        UserCentreRole.valid_from <= now,
        or_(UserCentreRole.expires_at.is_(None), UserCentreRole.expires_at > now),
    ]
    if not access.is_national:
        assignment_filters.append(UserCentreRole.centre_id.in_(access.centre_ids))
    assigned_user_count = db.exec(
        select(func.count(func.distinct(UserCentreRole.user_id))).where(*assignment_filters)
    ).one()
    can_edit = not role.is_system and _can_manage_role(access, role)
    return RoleCatalogueItem(
        id=role.id,
        name=role.name,
        label=role_label(role),
        description=role.description,
        is_system=role.is_system,
        is_active=role.is_active,
        is_default=role.is_default,
        is_national=role.is_national,
        owner_centre_id=role.owner_centre_id,
        version=role.version,
        permission_codes=role_permission_codes(db, role.id),
        assigned_user_count=int(assigned_user_count),
        can_edit=can_edit,
        can_archive=can_edit and role.is_active,
    )


def _can_manage_role(access: CurrentAccess, role: Role) -> bool:
    if role.is_system:
        return False
    try:
        require_role_permission(
            access,
            "role.manage",
            is_national=role.is_national,
            owner_centre_id=role.owner_centre_id,
        )
    except HTTPException:
        return False
    return True


@router.get(
    "/catalogue",
    response_model=RoleCatalogueResponse,
    dependencies=[Depends(require_permission("role.read", "role.assign", "role.manage"))],
)
def get_catalogue(*, db: SessionDep, access: CurrentAccess) -> RoleCatalogueResponse:
    roles = db.exec(select(Role).order_by(Role.is_system.desc(), Role.label, Role.name)).all()
    permissions = db.exec(select(Permission).order_by(Permission.module, Permission.code)).all()
    return RoleCatalogueResponse(
        roles=[
            _role_view(db, role, access)
            for role in roles
            if role.is_active
            and (
                access.is_national
                or (
                    not role.is_national
                    and (role.owner_centre_id is None or role.owner_centre_id in access.centre_ids)
                )
            )
        ],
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
    statement = select(Role).where(
        Role.label_key == role_label_key(label),
    )
    if role_id is not None:
        statement = statement.where(Role.id != role_id)
    if db.exec(statement).first() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A role with this name already exists.",
        )


def _ensure_owner_centre(db: SessionDep, centre_id: str | None) -> None:
    if centre_id is None:
        return
    centre = db.get(Centre, centre_id)
    if centre is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Centre not found.")
    if not centre.is_active:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Centre is inactive.")


def _get_custom_role(db: SessionDep, role_id: str) -> Role:
    db.execute(update(Role).where(Role.id == role_id).values(version=Role.version))
    role = db.exec(select(Role).where(Role.id == role_id).with_for_update()).first()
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


def _role_snapshot(db: SessionDep, role: Role) -> str:
    permission_codes = role_permission_codes(db, role.id)
    permission_catalogue = sorted(PERMISSIONS)
    permission_bits = sum(
        1 << index for index, code in enumerate(permission_catalogue) if code in permission_codes
    )
    bitmap_size = max(1, (len(permission_catalogue) + 7) // 8)
    permission_bitmap = (
        base64.urlsafe_b64encode(permission_bits.to_bytes(bitmap_size, "big"))
        .decode("ascii")
        .rstrip("=")
    )
    return json.dumps(
        {
            "label": role_label(role),
            "description_digest": hashlib.sha256(
                (role.description or "").encode("utf-8")
            ).hexdigest(),
            "description_length": len(role.description or ""),
            "is_active": role.is_active,
            "is_national": role.is_national,
            "owner_centre_id": role.owner_centre_id,
            "permission_catalogue": hashlib.sha256(
                "\n".join(permission_catalogue).encode("utf-8")
            ).hexdigest()[:12],
            "permission_bitmap": permission_bitmap,
            "permission_count": len(permission_codes),
            "version": role.version,
        },
        sort_keys=True,
    )


def _flush_role(db: SessionDep) -> None:
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A role with this name already exists.",
        ) from exc


def _commit_role(db: SessionDep) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A role with this name already exists.",
        ) from exc


@router.post(
    "",
    response_model=RoleCatalogueItem,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_privileged_permission("role.manage"))],
)
def create_role(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, body: RoleCreate
) -> RoleCatalogueItem:
    _ensure_unique_label(db, body.label)
    _ensure_owner_centre(db, body.owner_centre_id)
    validate_role_scope(
        access,
        is_national=body.is_national,
        owner_centre_id=body.owner_centre_id,
    )
    require_role_permission(
        access,
        "role.manage",
        is_national=body.is_national,
        owner_centre_id=body.owner_centre_id,
    )
    codes = validate_permission_ceiling(
        db,
        access,
        is_national=body.is_national,
        owner_centre_id=body.owner_centre_id,
        permission_codes=body.permission_codes,
    )
    role = Role(
        name=f"CUSTOM_{new_uuid().replace('-', '').upper()}",
        label=body.label,
        label_key=role_label_key(body.label),
        description=body.description,
        is_national=body.is_national,
        is_system=False,
        is_active=True,
        created_by=current_user.id,
        updated_by=current_user.id,
        owner_centre_id=body.owner_centre_id,
    )
    db.add(role)
    _flush_role(db)
    replace_role_permissions(db, role, codes)
    audit_service.record_registered(
        db,
        action="role.create",
        entity_type="role",
        entity_id=role.id,
        actor_id=current_user.id,
        field="role_definition",
        new_value=_role_snapshot(db, role),
        centre_id=role.owner_centre_id,
        reason=body.reason,
    )
    _commit_role(db)
    db.refresh(role)
    return _role_view(db, role, access)


@router.patch(
    "/{role_id}",
    response_model=RoleCatalogueItem,
    dependencies=[Depends(require_privileged_permission("role.manage"))],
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
    if role.owner_centre_id is not None and not access.can_access_centre(role.owner_centre_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Role is outside your scope."
        )
    require_role_permission(
        access,
        "role.manage",
        is_national=role.is_national,
        owner_centre_id=role.owner_centre_id,
    )
    _ensure_unique_label(db, body.label, role.id)
    codes = validate_permission_ceiling(
        db,
        access,
        is_national=role.is_national,
        owner_centre_id=role.owner_centre_id,
        permission_codes=body.permission_codes,
    )
    old_snapshot = _role_snapshot(db, role)
    result = db.execute(
        update(Role)
        .where(Role.id == role.id, Role.version == body.version, Role.is_active == True)  # noqa: E712
        .values(
            label=body.label,
            label_key=role_label_key(body.label),
            description=body.description,
            version=Role.version + 1,
            updated_by=current_user.id,
            updated_at=utc_now(),
        )
    )
    if result.rowcount != 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This role changed elsewhere. Reload it before saving.",
        )
    db.refresh(role)
    replace_role_permissions(db, role, codes)
    audit_service.record_registered(
        db,
        action="role.update",
        entity_type="role",
        entity_id=role.id,
        actor_id=current_user.id,
        field="role_definition",
        old_value=old_snapshot,
        new_value=_role_snapshot(db, role),
        centre_id=role.owner_centre_id,
        reason=body.reason,
    )
    _commit_role(db)
    db.refresh(role)
    return _role_view(db, role, access)


@router.post(
    "/{role_id}/clone",
    response_model=RoleCatalogueItem,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_privileged_permission("role.manage"))],
)
def clone_role(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    role_id: str,
    body: RoleClone,
) -> RoleCatalogueItem:
    db.execute(update(Role).where(Role.id == role_id).values(version=Role.version))
    source = db.exec(select(Role).where(Role.id == role_id).with_for_update()).first()
    if source is None or not source.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Role not found.")
    if not source.is_system:
        require_role_permission(
            access,
            "role.manage",
            is_national=source.is_national,
            owner_centre_id=source.owner_centre_id,
        )
    _ensure_unique_label(db, body.label)
    owner_centre_id = body.owner_centre_id
    if not source.is_national and not access.is_national and owner_centre_id is None:
        owner_centre_id = source.owner_centre_id
    validate_role_scope(
        access,
        is_national=source.is_national,
        owner_centre_id=owner_centre_id,
    )
    _ensure_owner_centre(db, owner_centre_id)
    require_role_permission(
        access,
        "role.manage",
        is_national=source.is_national,
        owner_centre_id=owner_centre_id,
    )
    codes = validate_permission_ceiling(
        db,
        access,
        is_national=source.is_national,
        owner_centre_id=owner_centre_id,
        permission_codes=role_permission_codes(db, source.id),
    )
    role = Role(
        name=f"CUSTOM_{new_uuid().replace('-', '').upper()}",
        label=body.label.strip(),
        label_key=role_label_key(body.label),
        description=body.description.strip(),
        is_national=source.is_national,
        is_system=False,
        created_by=current_user.id,
        updated_by=current_user.id,
        owner_centre_id=owner_centre_id,
    )
    db.add(role)
    _flush_role(db)
    replace_role_permissions(db, role, codes)
    audit_service.record_registered(
        db,
        action="role.clone",
        entity_type="role",
        entity_id=role.id,
        actor_id=current_user.id,
        field="role_definition",
        new_value=json.dumps(
            {"source_role": source.name, "role": _role_snapshot(db, role)},
            sort_keys=True,
        ),
        centre_id=role.owner_centre_id,
        reason=body.reason,
    )
    _commit_role(db)
    db.refresh(role)
    return _role_view(db, role, access)


@router.post(
    "/{role_id}/archive",
    response_model=RoleCatalogueItem,
    dependencies=[Depends(require_privileged_permission("role.manage"))],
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
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only national administrators can archive national roles.",
        )
    if role.owner_centre_id is not None and not access.can_access_centre(role.owner_centre_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Role is outside your scope."
        )
    require_role_permission(
        access,
        "role.manage",
        is_national=role.is_national,
        owner_centre_id=role.owner_centre_id,
    )
    now = utc_now()
    active_assignment = db.exec(
        select(UserCentreRole).where(
            UserCentreRole.role_id == role.id,
            UserCentreRole.revoked_at.is_(None),
            UserCentreRole.valid_from <= now,
            or_(UserCentreRole.expires_at.is_(None), UserCentreRole.expires_at > now),
        )
    ).first()
    if active_assignment is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Remove all active assignments before archiving this role.",
        )
    old_snapshot = _role_snapshot(db, role)
    result = db.execute(
        update(Role)
        .where(Role.id == role.id, Role.version == role.version, Role.is_active == True)  # noqa: E712
        .values(
            is_active=False,
            version=Role.version + 1,
            updated_by=current_user.id,
            updated_at=now,
        )
    )
    if result.rowcount != 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This role changed elsewhere. Reload it before archiving.",
        )
    db.refresh(role)
    audit_service.record_registered(
        db,
        action="role.archive",
        entity_type="role",
        entity_id=role.id,
        actor_id=current_user.id,
        field="role_definition",
        old_value=old_snapshot,
        new_value=_role_snapshot(db, role),
        centre_id=role.owner_centre_id,
        reason=body.reason,
    )
    _commit_role(db)
    db.refresh(role)
    return _role_view(db, role, access)
