"""FastAPI dependencies.

Provides:
- SessionDep     — SQLModel session injected via Depends
- CurrentUser    — authenticated User row resolved from local session cookie
- CurrentAuthSession — AuthSession for the current cookie (assurance gates)
- verify_roles() — decorator factory that checks UserCentreRole permissions
"""

from collections.abc import Callable, Iterable
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from sqlmodel import Session

from app.core.config import settings
from app.core.database import get_session
from app.models.user import AuthSession, User
from app.services import local_auth, privileged_assurance
from app.services.auth import EffectiveAccess, get_effective_access

# ---------------------------------------------------------------------------
# Session dependency
# ---------------------------------------------------------------------------

SessionDep = Annotated[Session, Depends(get_session)]

# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------


def _resolve_current_user(request: Request, db: SessionDep, *, allow_restricted: bool) -> User:
    """Resolve current local-session cookie and enforce CSRF for mutations."""
    try:
        user, auth_session = local_auth.authenticate_session(
            db, request.cookies.get(local_auth.SESSION_COOKIE_NAME)
        )
        if request.method not in local_auth.SAFE_METHODS:
            origin = request.headers.get("origin")
            if origin is not None and not settings.is_allowed_origin(origin):
                raise local_auth.AuthError("Untrusted request origin")
            local_auth.validate_csrf(request.headers.get("x-csrf-token"), auth_session)
        if auth_session.restricted and not allow_restricted:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="PASSWORD_CHANGE_REQUIRED",
            )
    except local_auth.AuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        ) from exc
    request.state.auth_session = auth_session
    return user


def _get_current_user(request: Request, db: SessionDep) -> User:
    return _resolve_current_user(request, db, allow_restricted=False)


def _get_current_user_allow_restricted(request: Request, db: SessionDep) -> User:
    return _resolve_current_user(request, db, allow_restricted=True)


CurrentUser = Annotated[User, Depends(_get_current_user)]
CurrentUserAllowRestricted = Annotated[User, Depends(_get_current_user_allow_restricted)]


def _get_current_auth_session(request: Request, _user: CurrentUser) -> AuthSession:
    """Return the AuthSession bound during ``_get_current_user``.

    Depends on ``CurrentUser`` so session resolution always runs first.
    Authorisation-unit tests override this dependency with an elevated session
    (see ``authz_client``) so RBAC matrix tests stay focused on permissions.
    """
    _ = _user
    session = getattr(request.state, "auth_session", None)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )
    return session


CurrentAuthSession = Annotated[AuthSession, Depends(_get_current_auth_session)]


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
def _get_current_access(current_user: CurrentUser, db: SessionDep) -> EffectiveAccess:
    """Resolve the current user's effective access from database roles."""
    return get_effective_access(db, current_user.id)


CurrentAccess = Annotated[EffectiveAccess, Depends(_get_current_access)]


def require_permission(*permissions: str):
    """Route dependency factory — gate a route behind one or more permissions.

    Returns a FastAPI dependency that raises 403 unless the current user holds
    **at least one** of *permissions* somewhere in their scope.  Attach it via
    the route's ``dependencies=[...]`` list::

        @router.get("", dependencies=[Depends(require_permission("sangat.read"))])
        def list_sangats(...): ...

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


def require_totp_assurance(
    auth_session: AuthSession,
    *,
    permission: str | None = None,
    on_denied: Callable[[], None] | None = None,
) -> None:
    """Enforce matrix-controlled TOTP, recording route-specific denial context first."""
    if permission is not None and not privileged_assurance.permission_requires_totp(permission):
        return
    try:
        privileged_assurance.assert_totp_assurance(auth_session)
    except PermissionError as exc:
        if on_denied is not None:
            on_denied()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc


def require_privileged_permission(*permissions: str):
    """Like ``require_permission`` plus TOTP session assurance (Plan 16)."""
    required = frozenset(permissions)

    def dependency(
        access: CurrentAccess,
        auth_session: CurrentAuthSession,
    ) -> EffectiveAccess:
        if not (required & access.all_permissions):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Requires one of permissions: {', '.join(sorted(required))}",
            )
        if privileged_assurance.any_permission_requires_totp(required):
            require_totp_assurance(auth_session)
        return access

    return dependency


def verify_roles(*role_names: str):
    """Deprecated role-based gate, kept as a thin dependency wrapper.

    Phase 2 moved to permission-first gating (:func:`require_permission`). This
    remains so any lingering reference keeps working: it 403s unless the user
    holds one of *role_names*.
    """
    wanted = frozenset(role_names)

    def dependency(access: CurrentAccess) -> EffectiveAccess:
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


def assert_centre_permission(
    access: EffectiveAccess, permission: str, centre_id: str | None
) -> None:
    """403 unless user can access centre and holds permission there."""
    if centre_id is None or permission not in access.tour_host_permissions.get(centre_id, ()):
        assert_centre_access(access, centre_id)
    if permission not in access.permissions_for(centre_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Requires permission: {permission}",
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


def allowed_centre_ids_for_permission(
    access: EffectiveAccess,
    permission: str,
    requested_centre_id: str | None = None,
) -> list[str] | None:
    """Return centres where user has permission, or fail closed."""
    return allowed_centre_ids_for_any_permission(access, (permission,), requested_centre_id)


def allowed_centre_ids_for_any_permission(
    access: EffectiveAccess,
    permissions: Iterable[str],
    requested_centre_id: str | None = None,
) -> list[str] | None:
    """Return centres where user holds any of *permissions*, or fail closed."""
    required = frozenset(permissions)
    detail = (
        f"Requires permission: {next(iter(required))}"
        if len(required) == 1
        else f"Requires one of permissions: {', '.join(sorted(required))}"
    )
    scoped = allowed_centre_ids(access, requested_centre_id)
    if scoped is None:
        if not required & access.permissions_for(None):
            permitted = [
                centre_id
                for centre_id in access.centre_ids
                if required & access.permissions_for(centre_id)
            ]
            if permitted:
                return sorted(permitted)
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)
        return None
    permitted = [centre_id for centre_id in scoped if required & access.permissions_for(centre_id)]
    if not permitted:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)
    return permitted
