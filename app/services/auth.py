"""Authorization service — effective permission resolution + RBAC seeding.

The single place that turns a user's ``UserCentreRole`` rows into the concrete
permission set the API enforces. Permissions are stored as data (seeded by the
``0007`` migration from :mod:`app.models.role_enum`) and read back here, so the
matrix can evolve via migration without code changes.

Scope rules (see :mod:`app.models.role_enum` for the rationale):

* national roles (``role.is_national``) grant their permissions everywhere;
* a non-national role scoped to ``centre_id`` grants only within that centre;
* a non-national role with ``centre_id = NULL`` grants nothing.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlmodel import Session, select

from app.core.config import settings
from app.models.role_enum import (
    PERMISSIONS,
    ROLE_META,
    ROLE_PERMISSIONS,
    permission_id,
    permission_module,
    role_id,
)
from app.models.role_enum import Role as RoleEnum
from app.models.user import Permission, Role, RolePermission, User, UserCentreRole


@dataclass(frozen=True)
class EffectiveAccess:
    """A user's resolved access, split by scope.

    ``national_permissions`` apply across every centre; ``centre_permissions``
    maps a ``centre_id`` to the permissions the user holds *only* within it.
    """

    national_permissions: frozenset[str]
    centre_permissions: dict[str, frozenset[str]]
    role_names: tuple[str, ...]
    is_national: bool

    @property
    def centre_ids(self) -> frozenset[str]:
        """Centres the user holds a (non-expired) scoped role in."""
        return frozenset(self.centre_permissions)

    @property
    def all_permissions(self) -> frozenset[str]:
        """Union of every permission the user holds *anywhere* (for UI gating)."""
        perms: set[str] = set(self.national_permissions)
        for scoped in self.centre_permissions.values():
            perms |= scoped
        return frozenset(perms)

    def permissions_for(self, centre_id: str | None = None) -> frozenset[str]:
        """Effective permissions in a given centre context.

        ``centre_id=None`` returns national-scope permissions only — a
        centre-scoped role does not grant "national" access.
        """
        perms: set[str] = set(self.national_permissions)
        if centre_id is not None:
            perms |= set(self.centre_permissions.get(centre_id, frozenset()))
        return frozenset(perms)

    def can_access_centre(self, centre_id: str | None) -> bool:
        """Whether the user may touch data belonging to ``centre_id``."""
        if self.is_national:
            return True
        if centre_id is None:
            return False
        return centre_id in self.centre_permissions


def _permissions_for_role(db: Session, role: Role) -> set[str]:
    """Permission codes granted by a role, read from the RolePermission matrix."""
    codes = db.exec(
        select(Permission.code)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .where(RolePermission.role_id == role.id)
    ).all()
    return set(codes)


def get_effective_access(db: Session, user_id: str | None) -> EffectiveAccess:
    """Resolve a user's full effective access across all their role assignments.

    Expired assignments (``expires_at <= now``) are ignored. Returns an empty
    access object for a missing/empty ``user_id``.
    """
    if not user_id:
        return EffectiveAccess(frozenset(), {}, (), False)

    rows = db.exec(
        select(UserCentreRole, Role)
        .join(Role, Role.id == UserCentreRole.role_id)
        .where(UserCentreRole.user_id == user_id)
    ).all()

    now = datetime.utcnow()
    national: set[str] = set()
    centre_perms: dict[str, set[str]] = {}
    role_names: set[str] = set()
    has_national = False

    for ucr, role in rows:
        if ucr.expires_at is not None and ucr.expires_at <= now:
            continue
        perms = _permissions_for_role(db, role)
        role_names.add(role.name)
        if role.is_national:
            has_national = True
            national |= perms
        elif ucr.centre_id is not None:
            centre_perms.setdefault(ucr.centre_id, set()).update(perms)
        # non-national role with NULL centre_id → grants nothing (no scope)

    return EffectiveAccess(
        national_permissions=frozenset(national),
        centre_permissions={cid: frozenset(p) for cid, p in centre_perms.items()},
        role_names=tuple(sorted(role_names)),
        is_national=has_national,
    )


def get_user_roles_and_permissions(
    db: Session, user_id: str | None, centre_id: str | None = None
) -> set[str]:
    """Return the effective permission set for a user in a centre context.

    The union of the user's national-scope permissions plus, when ``centre_id``
    is given, the permissions scoped to that centre. ``centre_id=None`` yields
    national-scope permissions only. A missing user yields an empty set.
    """
    return set(get_effective_access(db, user_id).permissions_for(centre_id))


# ---------------------------------------------------------------------------
# Bootstrap — granting the first NATIONAL_ADMIN (chicken-and-egg).
# ---------------------------------------------------------------------------


def grant_national_admin(db: Session, user: User) -> bool:
    """Grant NATIONAL_ADMIN (centre_id NULL, no expiry) to *user*.

    Idempotent and safe: only grants when the user currently has **zero** role
    assignments, so an existing admin / expired / already-scoped user is never
    re-granted (and no duplicate rows accrue). Returns True iff a grant was made.
    The caller need not commit — this commits its own insert.
    """
    existing = db.exec(
        select(UserCentreRole).where(UserCentreRole.user_id == user.id)
    ).first()
    if existing is not None:
        return False

    role = db.exec(select(Role).where(Role.name == RoleEnum.NATIONAL_ADMIN.value)).first()
    if role is None:
        return False

    db.add(
        UserCentreRole(
            user_id=user.id,
            role_id=role.id,
            centre_id=None,
            expires_at=None,
            granted_by=None,
        )
    )
    db.commit()
    return True


def maybe_bootstrap_admin(db: Session, user: User) -> bool:
    """Auto-grant NATIONAL_ADMIN when *user*'s email is in BOOTSTRAP_ADMIN_EMAILS
    and they have no roles yet. Returns True iff a grant was made."""
    emails = settings.bootstrap_admin_emails_list
    if not emails or not user.email or user.email.lower() not in emails:
        return False
    return grant_national_admin(db, user)


def _fetch_clerk_profile(clerk_user_id: str) -> tuple[str | None, str | None, str | None]:
    """(email, first_name, last_name) from the Clerk Backend API, or (None, …, …).

    Best-effort: needs ``CLERK_SECRET_KEY`` and never raises — a failure just
    yields blanks so provisioning can fall back to token claims / a placeholder.
    """
    if not settings.CLERK_SECRET_KEY:
        return None, None, None
    try:
        import httpx

        resp = httpx.get(
            f"https://api.clerk.com/v1/users/{clerk_user_id}",
            headers={"Authorization": f"Bearer {settings.CLERK_SECRET_KEY}"},
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json()
        emails = data.get("email_addresses") or []
        primary = data.get("primary_email_address_id")
        email = next((e.get("email_address") for e in emails if e.get("id") == primary), None)
        if email is None and emails:
            email = emails[0].get("email_address")
        return email, data.get("first_name"), data.get("last_name")
    except Exception:
        return None, None, None


def auto_provision_admin(db: Session, clerk_user_id: str, claims: dict | None = None) -> User:
    """Create a User for an unseen Clerk identity and grant NATIONAL_ADMIN.

    The permissive onboarding path behind ``settings.AUTO_PROVISION_ADMIN`` (the
    caller owns the gate). Email/name come from the Clerk Backend API when a
    secret key is set, else from the token claims, else a placeholder so the row
    is never emailless.
    """
    claims = claims or {}
    email, first, last = _fetch_clerk_profile(clerk_user_id)
    email = email or claims.get("email") or f"{clerk_user_id}@pending.local"
    user = User(
        clerk_user_id=clerk_user_id,
        email=email,
        first_name=first or claims.get("first_name") or "",
        last_name=last or claims.get("last_name") or "",
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    grant_national_admin(db, user)
    return user


# ---------------------------------------------------------------------------
# Seeding — shared by the Alembic seed migration and the test harness so there
# is exactly one definition of the seeded rows.
# ---------------------------------------------------------------------------


def seed_rbac(bind) -> None:
    """Insert the Role, Permission and RolePermission rows from role_enum.

    ``bind`` may be a SQLAlchemy ``Connection`` (Alembic) or ``Session``. The
    caller is responsible for committing.
    """
    now = datetime.utcnow()

    role_rows = [
        {
            "id": role_id(role),
            "name": role.value,
            "description": meta["description"],
            "is_default": meta["is_default"],
            "is_national": meta["is_national"],
            "created_by": None,
            "created_at": now,
            "updated_by": None,
            "updated_at": now,
        }
        for role, meta in ROLE_META.items()
    ]
    existing_role_ids = set(
        bind.execute(
            select(Role.id).where(Role.id.in_([row["id"] for row in role_rows]))
        ).scalars()
    )
    missing_role_rows = [row for row in role_rows if row["id"] not in existing_role_ids]
    if missing_role_rows:
        bind.execute(Role.__table__.insert(), missing_role_rows)

    seed_permissions(bind, PERMISSIONS)


def seed_permissions(bind, permission_codes) -> None:
    """Insert missing permissions and role links for ``permission_codes``."""
    now = datetime.utcnow()
    codes = [code for code in permission_codes if code in PERMISSIONS]
    if not codes:
        return

    permission_rows = [
        {
            "id": permission_id(code),
            "code": code,
            "module": permission_module(code),
            "description": desc,
            "created_by": None,
            "created_at": now,
            "updated_by": None,
            "updated_at": now,
        }
        for code, desc in PERMISSIONS.items()
        if code in codes
    ]
    existing_permission_ids = set(
        bind.execute(
            select(Permission.id).where(
                Permission.id.in_([row["id"] for row in permission_rows])
            )
        ).scalars()
    )
    missing_permission_rows = [
        row for row in permission_rows if row["id"] not in existing_permission_ids
    ]
    if missing_permission_rows:
        bind.execute(Permission.__table__.insert(), missing_permission_rows)

    role_permission_rows = [
        {"role_id": role_id(role), "permission_id": permission_id(code)}
        for role, codes in ROLE_PERMISSIONS.items()
        for code in codes
        if code in permission_codes
    ]
    role_ids = [row["role_id"] for row in role_permission_rows]
    permission_ids = [row["permission_id"] for row in role_permission_rows]
    existing_links = set(
        bind.execute(
            select(RolePermission.role_id, RolePermission.permission_id).where(
                RolePermission.role_id.in_(role_ids),
                RolePermission.permission_id.in_(permission_ids),
            )
        ).all()
    )
    missing_links = [
        row
        for row in role_permission_rows
        if (row["role_id"], row["permission_id"]) not in existing_links
    ]
    if missing_links:
        bind.execute(RolePermission.__table__.insert(), missing_links)
