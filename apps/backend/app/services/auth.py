"""Authorization service — effective permission resolution + RBAC seeding.

The single place that turns a user's ``UserCentreRole`` rows into the concrete
permission set the API enforces. Permissions are stored as data (seeded by the
``0007`` migration from :mod:`app.models.role_enum`) and read back here, so the
matrix can evolve via migration without code changes.

Scope rules (see :mod:`app.models.role_enum` for the rationale):

* national roles (``role.is_national``) grant their permissions everywhere;
* a non-national role scoped to ``centre_id`` grants only within that centre;
* a non-national role with ``all_centres`` grants at every active centre whose
  parent is null or active, resolved at request time;
* TOUR_COORDINATOR is the exception: it grants tour permissions only at its
  explicit active host(s), with no satellite inheritance or all-centres grant;
* a non-national role with ``centre_id = NULL`` and no ``all_centres`` grants nothing.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import MetaData, Table
from sqlmodel import Session, select

from app.core.config import settings
from app.core.time import utc_now
from app.models.centre import Centre
from app.models.role_enum import (
    NATIONAL_ONLY_PERMISSIONS,
    PERMISSIONS,
    ROLE_META,
    ROLE_PERMISSIONS,
    permission_id,
    permission_module,
    role_id,
)
from app.models.role_enum import Role as RoleEnum
from app.models.user import Permission, Role, RolePermission, User, UserCentreRole
from app.services.audit_service import record_registered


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
    # Tour-only grants must not widen general centre access. Some older modules
    # check a module permission globally, then filter rows only by centre_ids.
    tour_host_permissions: dict[str, frozenset[str]] = field(default_factory=dict)

    @property
    def centre_ids(self) -> frozenset[str]:
        """General centre scope; a host-only tour placement does not belong here."""
        return frozenset(self.centre_permissions)

    @property
    def all_permissions(self) -> frozenset[str]:
        """Union of every permission the user holds *anywhere* (for UI gating)."""
        perms: set[str] = set(self.national_permissions)
        for scoped in self.centre_permissions.values():
            perms |= scoped
        for scoped in self.tour_host_permissions.values():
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
            perms |= self.tour_host_permissions.get(centre_id, frozenset())
        return frozenset(perms)

    def can_access_centre(self, centre_id: str | None) -> bool:
        """Whether the user may touch data belonging to ``centre_id``."""
        if self.is_national:
            return True
        if centre_id is None:
            return False
        return centre_id in self.centre_permissions

    @property
    def can_plan_tours_nationally(self) -> bool:
        """The original national administrator gate, including its permission checks."""
        return (
            self.is_national
            and RoleEnum.NATIONAL_ADMIN.value in self.role_names
            and {
                "tour_eoi.read",
                "tour.manage",
            }.issubset(self.national_permissions)
        )

    def can_plan_tour_for(self, centre_id: str | None) -> bool:
        """Authorize a planner against its actual host, never the union of all grants."""
        if self.can_plan_tours_nationally:
            return True
        if centre_id is None:
            return False
        host_grant = self.tour_host_permissions.get(centre_id, frozenset())
        return "tour_eoi.allocate" in host_grant and "tour_eoi.read" in self.permissions_for(
            centre_id
        )

    @property
    def can_plan_tours(self) -> bool:
        """Whether any host can be planned; not authorization for a specific planner."""
        return self.can_plan_tours_nationally or any(
            self.can_plan_tour_for(centre_id) for centre_id in self.tour_host_permissions
        )


def _permissions_for_role(db: Session, role: Role) -> set[str]:
    """Permission codes granted by a role, read from the RolePermission matrix."""
    codes = db.exec(
        select(Permission.code)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .where(RolePermission.role_id == role.id)
    ).all()
    return set(codes)


@dataclass(frozen=True)
class _CentreTopology:
    centre_active: dict[str, bool]
    child_centres: dict[str, set[str]]
    # Active centres whose parent is null or active: the reach of an all-centres grant.
    reachable_centres: frozenset[str]


def _centre_topology(db: Session) -> _CentreTopology:
    centre_rows = db.execute(select(Centre.id, Centre.parent_centre_id, Centre.is_active)).all()
    centre_active = {centre_id: bool(is_active) for centre_id, _, is_active in centre_rows}
    child_centres: dict[str, set[str]] = {}
    reachable: set[str] = set()
    for centre_id, parent_id, is_active in centre_rows:
        if not is_active:
            continue
        if parent_id is None:
            reachable.add(centre_id)
        elif centre_active.get(parent_id, True):
            reachable.add(centre_id)
            child_centres.setdefault(parent_id, set()).add(centre_id)
    return _CentreTopology(centre_active, child_centres, frozenset(reachable))


def all_centres_reach(db: Session) -> frozenset[str]:
    """The centres an in-effect all-centres grant covers right now."""
    return _centre_topology(db).reachable_centres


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

    now = utc_now()
    topology = _centre_topology(db)
    child_centres = topology.child_centres
    centre_active = topology.centre_active
    national: set[str] = set()
    centre_perms: dict[str, set[str]] = {}
    tour_host_perms: dict[str, set[str]] = {}
    role_names: set[str] = set()
    has_national = False

    for ucr, role in rows:
        if ucr.valid_from > now:
            continue
        if ucr.expires_at is not None and ucr.expires_at <= now:
            continue
        if ucr.revoked_at is not None:
            continue
        if not role.is_active:
            continue
        tour_coordinator = role.name == RoleEnum.TOUR_COORDINATOR.value
        if tour_coordinator and (
            not role.is_system
            or role.is_national
            or ucr.centre_id is None
            or not centre_active.get(ucr.centre_id)
            or ucr.all_centres
        ):
            # Tour coordination is an explicit host placement, never an all-centres grant.
            continue
        if not role.is_system and not role.is_national:
            if role.owner_centre_id is None or ucr.centre_id != role.owner_centre_id:
                continue
        if (
            not role.is_national
            and ucr.centre_id is not None
            and centre_active.get(ucr.centre_id, True) is False
        ):
            continue
        perms = _permissions_for_role(db, role)
        if not role.is_national:
            perms -= NATIONAL_ONLY_PERMISSIONS
        role_names.add(role.name)
        if role.is_national:
            has_national = True
            national |= perms
        elif tour_coordinator and ucr.centre_id is not None:
            # This role covers only its assigned hosts, never their satellites or other modules.
            tour_host_perms.setdefault(ucr.centre_id, set()).update(
                perms & ROLE_PERMISSIONS[RoleEnum.TOUR_COORDINATOR]
            )
        elif ucr.centre_id is not None:
            scoped_centres = {ucr.centre_id} | child_centres.get(ucr.centre_id, set())
            for centre_id in scoped_centres:
                centre_perms.setdefault(centre_id, set()).update(perms)
        elif ucr.all_centres:
            for centre_id in topology.reachable_centres:
                centre_perms.setdefault(centre_id, set()).update(perms)
        # non-national role with NULL centre_id and no all_centres → grants nothing

    return EffectiveAccess(
        national_permissions=frozenset(national),
        centre_permissions={cid: frozenset(p) for cid, p in centre_perms.items()},
        role_names=tuple(sorted(role_names)),
        is_national=has_national,
        tour_host_permissions={cid: frozenset(p) for cid, p in tour_host_perms.items()},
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


def grant_national_admin(
    db: Session,
    user: User,
    *,
    actor_id: str | None = None,
    commit: bool = True,
) -> bool:
    """Grant NATIONAL_ADMIN (centre_id NULL, no expiry) to *user*.

    Idempotent and safe: only grants when the user currently has **zero** role
    assignments, so an existing admin / expired / already-scoped user is never
    re-granted (and no duplicate rows accrue). Returns True iff a grant was made.
    ``commit=False`` lets a caller include grant and user creation in one
    transaction.
    """
    existing = db.exec(select(UserCentreRole).where(UserCentreRole.user_id == user.id)).first()
    if existing is not None:
        return False

    role = db.exec(select(Role).where(Role.name == RoleEnum.NATIONAL_ADMIN.value)).first()
    if role is None:
        return False
    if actor_id is None:
        raise ValueError("bootstrap admin grant requires audit actor")

    db.add(
        UserCentreRole(
            user_id=user.id,
            role_id=role.id,
            centre_id=None,
            expires_at=None,
            granted_by=None if actor_id == "system" else actor_id,
        )
    )
    record_registered(
        db,
        action="user.role_grant.system" if actor_id == "system" else "user.role_grant",
        entity_type="user",
        entity_id=user.id,
        actor_id=actor_id,
        field="role",
        new_value=role.name,
        reason="bootstrap",
    )
    if commit:
        db.commit()
    return True


def maybe_bootstrap_admin(
    db: Session,
    user: User,
    *,
    actor_id: str | None = None,
    commit: bool = True,
) -> bool:
    """Auto-grant NATIONAL_ADMIN for configured bootstrap usernames."""
    usernames = settings.bootstrap_admin_usernames_list
    if not usernames or user.username.lower() not in usernames:
        return False
    return grant_national_admin(db, user, actor_id=actor_id, commit=commit)


# ---------------------------------------------------------------------------
# Seeding — shared by the Alembic seed migration and the test harness so there
# is exactly one definition of the seeded rows.
# ---------------------------------------------------------------------------


def seed_rbac(bind) -> None:
    """Insert the Role, Permission and RolePermission rows from role_enum.

    ``bind`` may be a SQLAlchemy ``Connection`` (Alembic) or ``Session``. The
    caller is responsible for committing.
    """
    now = utc_now()

    role_table = Table("role", MetaData(), autoload_with=bind)
    role_columns = {column.name for column in role_table.columns}
    role_rows = []
    for role, meta in ROLE_META.items():
        row = {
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
        for column, value in {
            "label": meta["label"],
            "is_system": True,
            "is_active": True,
            "version": 1,
            "label_key": meta["label"].strip().casefold(),
            "owner_centre_id": None,
        }.items():
            if column in role_columns:
                row[column] = value
        role_rows.append(row)
    existing_role_ids = set(
        bind.execute(select(Role.id).where(Role.id.in_([row["id"] for row in role_rows]))).scalars()
    )
    missing_role_rows = [row for row in role_rows if row["id"] not in existing_role_ids]
    if missing_role_rows:
        bind.execute(role_table.insert(), missing_role_rows)

    seed_permissions(bind, PERMISSIONS)


def seed_permissions(bind, permission_codes) -> None:
    """Insert missing permissions and role links for ``permission_codes``."""
    now = utc_now()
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
            select(Permission.id).where(Permission.id.in_([row["id"] for row in permission_rows]))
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
    # Historical revisions also use this helper. On upgrade of an existing database,
    # newer system roles in today's matrix may not have been introduced yet.
    candidates = {row["role_id"] for row in role_permission_rows}
    role_ids = set(bind.execute(select(Role.id).where(Role.id.in_(candidates))).scalars())
    role_permission_rows = [row for row in role_permission_rows if row["role_id"] in role_ids]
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
