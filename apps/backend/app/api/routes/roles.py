"""Role catalogue and custom-role management endpoints."""

from __future__ import annotations

import base64
import hashlib
import json
import zlib
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import Field, model_validator
from sqlalchemy import and_, func, or_, update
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
from app.models.user import Permission, Role, RolePermission, User, UserCentreRole
from app.services import audit_service
from app.services.privileged_assurance import PRIVILEGED_PERMISSIONS
from app.services.role_management import (
    lock_national_admin_guard,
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


class RoleCentreRef(SQLModel):
    id: str
    name: str
    timezone: str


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
    scheduled_user_count: int = 0
    can_edit: bool
    can_archive: bool


class RoleCatalogueResponse(SQLModel):
    roles: list[RoleCatalogueItem]
    permissions: list[PermissionCatalogueItem]
    centres: list[RoleCentreRef]
    can_assign: bool
    can_manage: bool
    total: int
    has_next: bool
    centres_has_next: bool = False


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
        if len(role_label_key(self.label)) > 120:
            raise ValueError("Role label is too long after normalisation.")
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
        if len(role_label_key(self.label)) > 120:
            raise ValueError("Role label is too long after normalisation.")
        return self


class RoleClone(SQLModel):
    label: str = Field(min_length=2, max_length=120)
    description: str = Field(min_length=5, max_length=500)
    permission_codes: list[str] = Field(min_length=1, max_length=100)
    reason: str = Field(min_length=5, max_length=500)
    owner_centre_id: Optional[str] = None

    @model_validator(mode="after")
    def validate_text(self) -> "RoleClone":
        self.label = self.label.strip()
        self.description = self.description.strip()
        self.reason = self.reason.strip()
        if len(self.label) < 2 or len(self.description) < 5 or len(self.reason) < 5:
            raise ValueError("Role label, description and reason are required.")
        if len(role_label_key(self.label)) > 120:
            raise ValueError("Role label is too long after normalisation.")
        return self


class RoleArchive(SQLModel):
    version: int = Field(ge=1)
    reason: str = Field(min_length=5, max_length=500)

    @model_validator(mode="after")
    def validate_reason(self) -> "RoleArchive":
        self.reason = self.reason.strip()
        if len(self.reason) < 5:
            raise ValueError("Archive reason is required.")
        return self


class RoleCatalogueQuery(SQLModel):
    limit: int = Field(default=200, ge=1, le=500)
    offset: int = Field(default=0, ge=0, le=100_000)
    centre_search: str | None = Field(default=None, max_length=100)


MAX_REFERENCE_CENTRES = 500
ADMINISTRATOR_PERMISSIONS = frozenset({"role.assign", "user.delete"})


def _ensure_national_admin_continuity(
    db: SessionDep, role: Role, permission_codes: list[str]
) -> None:
    if not role.is_national:
        return
    current_codes = set(role_permission_codes(db, role.id))
    if not current_codes.intersection(ADMINISTRATOR_PERMISSIONS):
        return
    if set(permission_codes).intersection(ADMINISTRATOR_PERMISSIONS):
        return
    now = utc_now()
    admin_user_ids = db.exec(
        select(UserCentreRole.user_id)
        .join(User, User.id == UserCentreRole.user_id)
        .join(Role, Role.id == UserCentreRole.role_id)
        .join(RolePermission, RolePermission.role_id == Role.id)
        .join(Permission, Permission.id == RolePermission.permission_id)
        .where(
            Role.id != role.id,
            Role.is_national == True,  # noqa: E712
            Role.is_active == True,  # noqa: E712
            Permission.code.in_(ADMINISTRATOR_PERMISSIONS),
            User.is_active == True,  # noqa: E712
            UserCentreRole.revoked_at.is_(None),
            UserCentreRole.valid_from <= now,
            UserCentreRole.expires_at.is_(None),
        )
        .with_for_update()
    ).all()
    remaining_admins = len(set(admin_user_ids))
    if remaining_admins == 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Keep one non-expiring national administrator before removing "
                "administrator permissions."
            ),
        )


def _role_view(
    db: SessionDep,
    role: Role,
    access: CurrentAccess,
    *,
    permission_codes: list[str] | None = None,
    assigned_user_count: int | None = None,
    scheduled_user_count: int | None = None,
) -> RoleCatalogueItem:
    now = utc_now()
    assignment_filters = [
        UserCentreRole.role_id == role.id,
        UserCentreRole.revoked_at.is_(None),
        UserCentreRole.valid_from <= now,
        or_(UserCentreRole.expires_at.is_(None), UserCentreRole.expires_at > now),
    ]
    visible_centres = _role_visible_centres(access, role)
    if role.is_national:
        assignment_filters.append(UserCentreRole.centre_id.is_(None))
    elif visible_centres is not None:
        assignment_filters.append(UserCentreRole.centre_id.in_(visible_centres))
    if assigned_user_count is None:
        assignment_count = select(func.count(func.distinct(UserCentreRole.user_id))).join(
            User, User.id == UserCentreRole.user_id
        )
        assignment_count = assignment_count.where(
            User.is_active == True,  # noqa: E712
            *assignment_filters,  # noqa: E712
        )
        if not role.is_national:
            assignment_count = assignment_count.join(
                Centre, Centre.id == UserCentreRole.centre_id
            ).where(
                Centre.is_active == True  # noqa: E712
            )
        assigned_user_count = db.exec(assignment_count).one()
    if scheduled_user_count is None:
        scheduled_count = select(func.count(func.distinct(UserCentreRole.user_id))).join(
            User, User.id == UserCentreRole.user_id
        )
        scheduled_count = scheduled_count.where(
            User.is_active == True,  # noqa: E712
            UserCentreRole.role_id == role.id,
            UserCentreRole.revoked_at.is_(None),
            UserCentreRole.valid_from > now,
            or_(UserCentreRole.expires_at.is_(None), UserCentreRole.expires_at > now),
        )
        if role.is_national:
            scheduled_count = scheduled_count.where(UserCentreRole.centre_id.is_(None))
        elif visible_centres is not None:
            scheduled_count = scheduled_count.where(UserCentreRole.centre_id.in_(visible_centres))
        if not role.is_national:
            scheduled_count = scheduled_count.join(
                Centre, Centre.id == UserCentreRole.centre_id
            ).where(Centre.is_active == True)  # noqa: E712
        scheduled_user_count = db.exec(scheduled_count).one()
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
        permission_codes=permission_codes
        if permission_codes is not None
        else role_permission_codes(db, role.id),
        assigned_user_count=int(assigned_user_count),
        scheduled_user_count=int(scheduled_user_count),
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


def _role_visible_centres(access: CurrentAccess, role: Role) -> list[str] | None:
    permissions = ("role.read", "role.assign", "role.manage")
    if role.is_national:
        return None if any(p in access.permissions_for(None) for p in permissions) else []
    if role.owner_centre_id is not None:
        return (
            [role.owner_centre_id]
            if any(p in access.permissions_for(role.owner_centre_id) for p in permissions)
            else []
        )
    if any(p in access.permissions_for(None) for p in permissions):
        return None
    return [
        centre_id
        for centre_id in access.centre_ids
        if any(p in access.permissions_for(centre_id) for p in permissions)
    ]


@router.get(
    "/catalogue",
    response_model=RoleCatalogueResponse,
    dependencies=[Depends(require_permission("role.read", "role.assign", "role.manage"))],
)
def get_catalogue(
    *, db: SessionDep, access: CurrentAccess, query: RoleCatalogueQuery = Depends()
) -> RoleCatalogueResponse:
    global_scope = any(
        permission in access.permissions_for(None)
        for permission in ("role.read", "role.assign", "role.manage")
    )
    role_statement = select(Role).where(Role.is_active == True)  # noqa: E712
    if not global_scope:
        visible_centre_ids = [
            centre_id
            for centre_id in access.centre_ids
            if any(
                permission in access.permissions_for(centre_id)
                for permission in ("role.read", "role.assign", "role.manage")
            )
        ]
        if not visible_centre_ids:
            roles: list[Role] = []
            total_roles = 0
        else:
            role_statement = role_statement.where(
                Role.is_national == False,  # noqa: E712
                or_(Role.owner_centre_id.is_(None), Role.owner_centre_id.in_(visible_centre_ids)),
            )
            total_roles = db.exec(select(func.count()).select_from(role_statement.subquery())).one()
            roles = db.exec(
                role_statement.order_by(Role.is_system.desc(), Role.label, Role.name)
                .offset(query.offset)
                .limit(query.limit)
            ).all()
    else:
        total_roles = db.exec(select(func.count()).select_from(role_statement.subquery())).one()
        roles = db.exec(
            role_statement.order_by(Role.is_system.desc(), Role.label, Role.name)
            .offset(query.offset)
            .limit(query.limit)
        ).all()
    permissions = db.exec(select(Permission).order_by(Permission.module, Permission.code)).all()
    visible_permission_codes = set(access.permissions_for(None))
    for centre_id in access.centre_ids:
        visible_permission_codes.update(access.permissions_for(centre_id))
    centre_ids = (
        None
        if any(
            p in access.permissions_for(None) for p in ("role.read", "role.assign", "role.manage")
        )
        else [
            centre_id
            for centre_id in access.centre_ids
            if any(
                p in access.permissions_for(centre_id)
                for p in ("role.read", "role.assign", "role.manage")
            )
        ]
    )
    centre_statement = select(Centre).where(Centre.is_active == True)  # noqa: E712
    centre_search = query.centre_search.strip() if query.centre_search else ""
    if centre_search:
        centre_term = f"%{centre_search}%"
        centre_statement = centre_statement.where(
            or_(Centre.name.ilike(centre_term), Centre.code.ilike(centre_term))
        )
    if centre_ids is not None and not centre_ids:
        centre_rows: list[Centre] = []
    else:
        centre_query = centre_statement.order_by(Centre.name).limit(MAX_REFERENCE_CENTRES + 1)
        if centre_ids is not None:
            centre_query = centre_query.where(Centre.id.in_(centre_ids))
        centre_rows = db.exec(centre_query).all()
    centres_has_next = len(centre_rows) > MAX_REFERENCE_CENTRES
    if centres_has_next:
        centre_rows = centre_rows[:MAX_REFERENCE_CENTRES]
    centres = [
        RoleCentreRef(id=centre.id, name=centre.name, timezone=centre.timezone)
        for centre in centre_rows
    ]
    visible_roles = [
        role for role in roles if role.is_active and _role_visible_centres(access, role) != []
    ]
    role_ids = [role.id for role in visible_roles]
    permission_map: dict[str, list[str]] = {role_id: [] for role_id in role_ids}
    if role_ids:
        for role_id, code in db.exec(
            select(RolePermission.role_id, Permission.code)
            .join(Permission, Permission.id == RolePermission.permission_id)
            .where(RolePermission.role_id.in_(role_ids))
        ).all():
            permission_map[role_id].append(code)

    count_filters = []
    for role in visible_roles:
        visible_centres = _role_visible_centres(access, role)
        if role.is_national:
            count_filters.append(
                and_(
                    UserCentreRole.role_id == role.id,
                    UserCentreRole.centre_id.is_(None),
                )
            )
        elif visible_centres is None:
            count_filters.append(
                and_(
                    UserCentreRole.role_id == role.id,
                    UserCentreRole.centre_id.is_not(None),
                    Centre.is_active == True,  # noqa: E712
                )
            )
        elif visible_centres:
            count_filters.append(
                and_(
                    UserCentreRole.role_id == role.id,
                    UserCentreRole.centre_id.in_(visible_centres),
                    Centre.is_active == True,  # noqa: E712
                )
            )
    count_map: dict[str, int] = {}
    scheduled_count_map: dict[str, int] = {}
    if count_filters:
        count_now = utc_now()
        count_rows = db.exec(
            select(
                UserCentreRole.role_id,
                func.count(func.distinct(UserCentreRole.user_id)),
            )
            .join(User, User.id == UserCentreRole.user_id)
            .join(Centre, Centre.id == UserCentreRole.centre_id, isouter=True)
            .where(
                User.is_active == True,  # noqa: E712
                UserCentreRole.revoked_at.is_(None),
                UserCentreRole.valid_from <= count_now,
                or_(UserCentreRole.expires_at.is_(None), UserCentreRole.expires_at > count_now),
                or_(*count_filters),
            )
            .group_by(UserCentreRole.role_id)
        ).all()
        count_map = {role_id: int(count) for role_id, count in count_rows}
        scheduled_rows = db.exec(
            select(
                UserCentreRole.role_id,
                func.count(func.distinct(UserCentreRole.user_id)),
            )
            .join(User, User.id == UserCentreRole.user_id)
            .join(Centre, Centre.id == UserCentreRole.centre_id, isouter=True)
            .where(
                User.is_active == True,  # noqa: E712
                UserCentreRole.revoked_at.is_(None),
                UserCentreRole.valid_from > count_now,
                or_(UserCentreRole.expires_at.is_(None), UserCentreRole.expires_at > count_now),
                or_(*count_filters),
            )
            .group_by(UserCentreRole.role_id)
        ).all()
        scheduled_count_map = {role_id: int(count) for role_id, count in scheduled_rows}

    return RoleCatalogueResponse(
        roles=[
            _role_view(
                db,
                role,
                access,
                permission_codes=sorted(permission_map[role.id]),
                assigned_user_count=count_map.get(role.id, 0),
                scheduled_user_count=scheduled_count_map.get(role.id, 0),
            )
            for role in visible_roles
        ],
        permissions=[
            PermissionCatalogueItem(
                code=permission.code,
                module=permission.module,
                description=permission.description,
                requires_totp=permission.code in PRIVILEGED_PERMISSIONS,
            )
            for permission in permissions
            if permission.code in visible_permission_codes
        ],
        centres=centres,
        can_assign="role.assign" in access.all_permissions,
        can_manage="role.manage" in access.all_permissions,
        total=int(total_roles),
        has_next=(
            query.offset + len(visible_roles) < total_roles
            and query.offset + query.limit <= 100_000
        ),
        centres_has_next=centres_has_next,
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
    snapshot = {
        "permission_snapshot_version": 1,
        "role_name": role.name,
        "permission_codes": permission_codes,
        "label": role_label(role),
        "description_digest": hashlib.sha256((role.description or "").encode("utf-8")).hexdigest(),
        "description_length": len(role.description or ""),
        "is_active": role.is_active,
        "is_national": role.is_national,
        "owner_centre_id": role.owner_centre_id,
        "permission_count": len(permission_codes),
        "version": role.version,
    }
    encoded = json.dumps(snapshot, separators=(",", ":"), sort_keys=True)
    if len(encoded) > 500:
        compressed = base64.urlsafe_b64encode(zlib.compress(encoded.encode("utf-8"), level=9))
        snapshot = {
            "permission_snapshot_version": 1,
            "permission_snapshot_encoding": "zlib+base64-json",
            "permission_snapshot": compressed.decode("ascii"),
        }
        encoded = json.dumps(snapshot, separators=(",", ":"), sort_keys=True)
    if len(encoded) > 500:
        # Still too large for audit_log old/new_value (500) — store digests only.
        codes_blob = json.dumps(permission_codes, separators=(",", ":"), sort_keys=True)
        codes_digest = hashlib.sha256(codes_blob.encode("utf-8")).hexdigest()
        description_digest = hashlib.sha256((role.description or "").encode("utf-8")).hexdigest()
        snapshot = {
            "permission_snapshot_version": 1,
            "permission_snapshot_encoding": "sha256-codes",
            "role_name": role.name,
            "permission_codes_sha256": codes_digest,
            "permission_count": len(permission_codes),
            "label": role_label(role),
            "description_digest": description_digest,
            "is_active": role.is_active,
            "is_national": role.is_national,
            "owner_centre_id": role.owner_centre_id,
            "version": role.version,
        }
        encoded = json.dumps(snapshot, separators=(",", ":"), sort_keys=True)
    return encoded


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
    _ensure_unique_label(db, body.label)
    _ensure_owner_centre(db, body.owner_centre_id)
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
    lock_national_admin_guard(db)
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
    _ensure_national_admin_continuity(db, role, codes)
    old_snapshot = _role_snapshot(db, role)
    try:
        result = db.execute(
            update(Role)
            .where(
                Role.id == role.id,
                Role.version == body.version,
                Role.is_active == True,  # noqa: E712
            )
            .values(
                label=body.label,
                label_key=role_label_key(body.label),
                description=body.description,
                version=Role.version + 1,
                updated_by=current_user.id,
                updated_at=utc_now(),
            )
        )
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A role with this name already exists.",
        ) from exc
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
        permission_codes=body.permission_codes,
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
        old_value=_role_snapshot(db, source),
        new_value=_role_snapshot(db, role),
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
    lock_national_admin_guard(db)
    role = _get_custom_role(db, role_id)
    if role.version != body.version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This role changed elsewhere. Reload it before archiving.",
        )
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
        select(UserCentreRole)
        .join(User, User.id == UserCentreRole.user_id)
        .where(
            UserCentreRole.role_id == role.id,
            User.is_active == True,  # noqa: E712
            UserCentreRole.revoked_at.is_(None),
            or_(
                UserCentreRole.valid_from > now,
                and_(
                    UserCentreRole.valid_from <= now,
                    or_(UserCentreRole.expires_at.is_(None), UserCentreRole.expires_at > now),
                ),
            ),
        )
    ).first()
    if active_assignment is not None and not role.is_national:
        active_assignment = db.exec(
            select(UserCentreRole)
            .join(User, User.id == UserCentreRole.user_id)
            .join(Centre, Centre.id == UserCentreRole.centre_id)
            .where(
                UserCentreRole.role_id == role.id,
                User.is_active == True,  # noqa: E712
                Centre.is_active == True,  # noqa: E712
                UserCentreRole.revoked_at.is_(None),
                or_(
                    UserCentreRole.valid_from > now,
                    and_(
                        UserCentreRole.valid_from <= now,
                        or_(
                            UserCentreRole.expires_at.is_(None),
                            UserCentreRole.expires_at > now,
                        ),
                    ),
                ),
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
        .where(Role.id == role.id, Role.version == body.version, Role.is_active == True)  # noqa: E712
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
