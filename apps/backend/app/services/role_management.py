"""Safe custom-role operations shared by role-management routes."""

from __future__ import annotations

from collections.abc import Iterable

from fastapi import HTTPException, status
from sqlmodel import Session, select

from app.api.deps import CurrentAccess
from app.models.role_enum import NATIONAL_ONLY_PERMISSIONS
from app.models.user import Permission, Role, RolePermission


def lock_national_admin_guard(db: Session) -> None:
    """Serialise mutations that can remove national administrator access."""
    db.exec(
        select(Role.id)
        .where(Role.is_system == True, Role.is_national == True)  # noqa: E712
        .order_by(Role.id)
        .limit(1)
        .with_for_update()
    ).first()


def normalise_permission_codes(codes: Iterable[str]) -> list[str]:
    """Return stable, unique permission codes or reject malformed input."""
    normalised = sorted({code.strip() for code in codes if code.strip()})
    if not normalised:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Select at least one permission for this role.",
        )
    return normalised


def role_label_key(label: str) -> str:
    """Return comparison key used to keep role names human-friendly and unique."""
    return " ".join(label.strip().casefold().split())


def validate_role_scope(
    access: CurrentAccess, *, is_national: bool, owner_centre_id: str | None
) -> None:
    """Validate national or centre ownership before role definition changes."""
    if is_national and owner_centre_id is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="National roles apply everywhere and cannot have a centre owner.",
        )
    if not is_national and owner_centre_id is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Choose the centre this role belongs to.",
        )
    if owner_centre_id is not None and not access.can_access_centre(owner_centre_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Role belongs to a centre outside your access.",
        )


def require_role_permission(
    access: CurrentAccess,
    permission: str,
    *,
    is_national: bool,
    owner_centre_id: str | None,
) -> None:
    """Require permission in exact role scope, not only somewhere in access."""
    scope = None if is_national or owner_centre_id is None else owner_centre_id
    if permission not in access.permissions_for(scope):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Requires permission in this role scope: {permission}",
        )


def validate_permission_ceiling(
    db: Session,
    access: CurrentAccess,
    *,
    is_national: bool,
    owner_centre_id: str | None,
    permission_codes: Iterable[str],
) -> list[str]:
    """Reject unknown permissions and grants beyond actor's effective ceiling."""
    codes = normalise_permission_codes(permission_codes)
    known = set(db.exec(select(Permission.code)).all())
    unknown = sorted(set(codes) - known)
    if unknown:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unknown permissions: {', '.join(unknown)}",
        )
    if is_national and (
        not access.is_national or "role.manage" not in access.permissions_for(None)
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only national administrators can create national roles.",
        )
    if not is_national:
        national_only = sorted(set(codes) & NATIONAL_ONLY_PERMISSIONS)
        if national_only:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    "Only national roles can include shared configuration permissions: "
                    + ", ".join(national_only)
                ),
            )
    ceiling = (
        access.permissions_for(None)
        if is_national
        else access.permissions_for(owner_centre_id)
        if owner_centre_id is not None
        else access.all_permissions
    )
    outside_ceiling = sorted(set(codes) - ceiling)
    if outside_ceiling:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Role includes permissions outside your own access ceiling.",
        )
    return codes


def role_permission_codes(db: Session, role_id: str) -> list[str]:
    """Read role permissions from runtime database rows."""
    return sorted(
        db.exec(
            select(Permission.code)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .where(RolePermission.role_id == role_id)
        ).all()
    )


def replace_role_permissions(db: Session, role: Role, codes: Iterable[str]) -> None:
    """Replace custom-role links in current transaction."""
    db.execute(RolePermission.__table__.delete().where(RolePermission.role_id == role.id))
    permissions = db.exec(select(Permission).where(Permission.code.in_(list(codes)))).all()
    for permission in permissions:
        db.add(RolePermission(role_id=role.id, permission_id=permission.id))


def role_label(role: Role) -> str:
    """Return human-facing label with safe fallback for older seeded rows."""
    if role.label:
        return role.label
    return role.name.replace("_", " ").title()
