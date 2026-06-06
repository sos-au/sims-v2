"""FastAPI dependencies.

Provides:
- SessionDep     — SQLModel session injected via Depends
- CurrentUser    — authenticated User row resolved from Clerk JWT
- verify_roles() — decorator factory that checks UserCentreRole permissions
"""

from collections.abc import Generator
from functools import wraps
from typing import Annotated, Any

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError
from sqlmodel import Session, select

from app.core.database import get_session
from app.core.security import verify_clerk_token
from app.models.user import User, UserCentreRole

# ---------------------------------------------------------------------------
# Session dependency
# ---------------------------------------------------------------------------

SessionDep = Annotated[Session, Depends(get_session)]

# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

_bearer_scheme = HTTPBearer(auto_error=True)


def _get_current_user(
    db: SessionDep,
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(_bearer_scheme)],
) -> User:
    """Verify Clerk JWT and return the matching User row."""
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
# Role-based access control
# ---------------------------------------------------------------------------


def verify_roles(*role_names: str):
    """Decorator factory: ensure the current user holds one of *role_names*.

    Usage::

        @verify_roles("NATIONAL_ADMIN", "CENTRE_ADMIN")
        @router.get("/something")
        def handler(*, db: SessionDep, current_user: CurrentUser):
            ...

    The decorator reads ``centre_id`` from the request path parameters
    (injected as ``**kwargs`` by FastAPI) when present, so centre-scoped
    roles are checked correctly.  For national roles ``centre_id`` may be
    absent — the check then matches any UserCentreRole with ``centre_id=NULL``
    and the named role.
    """

    def decorator(func: Any) -> Any:
        @wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            db: Session = kwargs.get("db")  # type: ignore[assignment]
            current_user: User = kwargs.get("current_user")  # type: ignore[assignment]
            centre_id: str | None = kwargs.get("centre_id")

            if db is None or current_user is None:
                raise RuntimeError(
                    "verify_roles requires 'db: SessionDep' and 'current_user: CurrentUser' "
                    "in the handler signature."
                )

            stmt = (
                select(UserCentreRole)
                .join(UserCentreRole.role)  # type: ignore[arg-type]
                .where(UserCentreRole.user_id == current_user.id)
            )

            if centre_id:
                stmt = stmt.where(
                    (UserCentreRole.centre_id == centre_id)
                    | (UserCentreRole.centre_id.is_(None))  # national role covers all centres
                )

            from app.models.user import Role  # local import to avoid circular

            stmt = stmt.where(Role.name.in_(list(role_names)))
            match = db.exec(stmt).first()

            if match is None:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Requires one of roles: {', '.join(role_names)}",
                )

            return func(*args, **kwargs)

        return wrapper

    return decorator
