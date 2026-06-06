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

from collections.abc import Generator
from functools import wraps
from typing import Annotated, Any

from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError
from sqlmodel import Session, select

from app.core.config import settings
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

            # In development, the dev user bypasses role checks
            if settings.APP_ENV == "development" and current_user.clerk_user_id == _DEV_CLERK_ID:
                return func(*args, **kwargs)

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
