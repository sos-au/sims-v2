"""FastAPI dependencies.

Provides:
- SessionDep     — SQLModel session injected via Depends
- CurrentUser    — authenticated User row resolved from Clerk JWT
- verify_roles() — decorator factory that checks UserCentreRole permissions

Development bypass:
  When APP_ENV=development, if there is no valid Bearer token OR the header
  X-Dev-User: 1 is present, we resolve to a singleton dev user
  (email=dev@sims.org.au, clerk_user_id=dev-local).  This allows all
  endpoints to be exercised with plain curl without Clerk.
"""

from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError
from sqlmodel import Session, select

from app.core.config import settings
from app.core.database import get_session
from app.core.security import verify_clerk_token
from app.models.role_enum import ALL_PERMISSIONS
from app.models.user import User
from app.services.auth import EffectiveAccess, get_effective_access

# ---------------------------------------------------------------------------
# Session dependency
# ---------------------------------------------------------------------------

SessionDep = Annotated[Session, Depends(get_session)]

# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

# auto_error=False so we get None rather than 401 when no Bearer is present
_bearer_scheme = HTTPBearer(auto_error=False)

_DEV_CLERK_ID = "dev-local"
_DEV_EMAIL = "dev@sims.org.au"


def _get_or_create_dev_user(db: Session) -> User:
    """Get-or-create the singleton development user."""
    user = db.exec(select(User).where(User.clerk_user_id == _DEV_CLERK_ID)).first()
    if user is None:
        user = User(
            clerk_user_id=_DEV_CLERK_ID,
            email=_DEV_EMAIL,
            first_name="Dev",
            last_name="User",
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    return user


def _get_current_user(
    request: Request,
    db: SessionDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    x_dev_user: Annotated[str | None, Header(alias="X-Dev-User")] = None,
) -> User:
    """Verify Clerk JWT and return the matching User row.

    In development mode, falls back to a singleton dev user when no valid
    Bearer token is present or when X-Dev-User: 1 header is supplied.
    """
    is_dev = settings.APP_ENV == "development"

    # --- Dev bypass: explicit header or no token at all ---
    if is_dev:
        use_dev = x_dev_user is not None
        if not use_dev and (credentials is None or not credentials.credentials):
            use_dev = True

        if use_dev:
            return _get_or_create_dev_user(db)

    # --- Normal Clerk verification path ---
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        claims = verify_clerk_token(credentials.credentials)
    except (JWTError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid or expired token: {exc}",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    clerk_user_id: str = claims.get("sub", "")
    if not clerk_user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token missing 'sub' claim",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = db.exec(select(User).where(User.clerk_user_id == clerk_user_id)).first()
    if user is None:
        if settings.AUTO_PROVISION_ADMIN:
            from app.services.auth import auto_provision_admin

            user = auto_provision_admin(db, clerk_user_id, claims)
        else:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not found. Please complete registration.",
            )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive.",
        )
    return user


CurrentUser = Annotated[User, Depends(_get_current_user)]

# ---------------------------------------------------------------------------
# Permission-based access control
# ---------------------------------------------------------------------------
#
# Two layers, deliberately separate:
#   1. require_permission(...) — a *route dependency* that 403s unless the user
#      holds (at least one of) the named permissions anywhere in their scope.
#   2. centre scoping — per-row / per-query isolation enforced inside the
#      handler via assert_centre_access() / allowed_centre_ids(), so a
#      CENTRE_ADMIN of centre X cannot read or write centre Y's data.
#
# The development bypass (see _get_current_user) is preserved: the singleton
# dev user resolves to a synthetic national-superuser access object so plain
# curl keeps working without Clerk or seeded roles.

# A national role granting every permission — used only for the dev bypass user.
_DEV_SUPERUSER_ACCESS = EffectiveAccess(
    national_permissions=ALL_PERMISSIONS,
    centre_permissions={},
    role_names=("DEV_SUPERUSER",),
    is_national=True,
)


def _is_dev_user(user: User) -> bool:
    return settings.APP_ENV == "development" and user.clerk_user_id == _DEV_CLERK_ID


def _get_current_access(current_user: CurrentUser, db: SessionDep) -> EffectiveAccess:
    """Resolve the current user's effective access (dev user → superuser)."""
    if _is_dev_user(current_user):
        return _DEV_SUPERUSER_ACCESS
    return get_effective_access(db, current_user.id)


CurrentAccess = Annotated[EffectiveAccess, Depends(_get_current_access)]


def require_permission(*permissions: str):
    """Route dependency factory — gate a route behind one or more permissions.

    Returns a FastAPI dependency that raises 403 unless the current user holds
    **at least one** of *permissions* somewhere in their scope.  Attach it via
    the route's ``dependencies=[...]`` list::

        @router.get("", dependencies=[Depends(require_permission("member.read"))])
        def list_members(...): ...

    Centre-level isolation is *not* done here — handlers that touch a specific
    centre's rows call :func:`assert_centre_access` / :func:`allowed_centre_ids`.
    """
    required = frozenset(permissions)

    def dependency(access: CurrentAccess) -> EffectiveAccess:
        if not (required & access.all_permissions):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Requires one of permissions: {', '.join(sorted(required))}",
            )
        return access

    return dependency


def verify_roles(*role_names: str):
    """Deprecated role-based gate, kept as a thin dependency wrapper.

    Phase 2 moved to permission-first gating (:func:`require_permission`). This
    remains so any lingering reference keeps working: it 403s unless the user
    holds one of *role_names* (the dev/superuser bypass still applies).
    """
    wanted = frozenset(role_names)

    def dependency(access: CurrentAccess) -> EffectiveAccess:
        if access.is_national and "DEV_SUPERUSER" in access.role_names:
            return access
        if not (wanted & set(access.role_names)):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Requires one of roles: {', '.join(sorted(wanted))}",
            )
        return access

    return dependency


# ---------------------------------------------------------------------------
# Centre scoping helpers
# ---------------------------------------------------------------------------


def assert_centre_access(access: EffectiveAccess, centre_id: str | None) -> None:
    """403 unless the user is national or scoped to ``centre_id``.

    Used by single-resource get/update/delete handlers after resolving the
    row's owning centre, so cross-centre access is rejected per row.
    """
    if not access.can_access_centre(centre_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this centre's data.",
        )


def allowed_centre_ids(
    access: EffectiveAccess, requested_centre_id: str | None = None
) -> list[str] | None:
    """Centre ids a list query should be limited to.

    * ``None``  → no restriction (national user, no explicit filter).
    * ``[...]`` → restrict ``centre_id`` to these ids.
    * ``[]``    → user has no centre scope at all → the query should match no rows.

    Raises 403 if a non-national user explicitly requests a centre outside their
    scope.
    """
    if access.is_national:
        return [requested_centre_id] if requested_centre_id else None
    allowed = set(access.centre_ids)
    if requested_centre_id is not None:
        if requested_centre_id not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have access to this centre's data.",
            )
        return [requested_centre_id]
    return sorted(allowed)
