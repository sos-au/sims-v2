"""Local authentication routes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response, status
from sqlmodel import SQLModel, select

from app.api.deps import CurrentUser, SessionDep
from app.core.config import settings
from app.models.user import LocalCredential, User
from app.services import local_auth

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(SQLModel):
    username: str
    password: str


class LoginResponse(SQLModel):
    id: str
    username: str
    email: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    csrf_token: str


class CsrfResponse(SQLModel):
    csrf_token: str


class PasswordChangeRequest(SQLModel):
    current_password: str
    new_password: str


class ResetRequest(SQLModel):
    username: str


class ResetConfirmRequest(SQLModel):
    token: str
    new_password: str


class InvitationAcceptRequest(SQLModel):
    token: str
    password: str


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=local_auth.SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        secure=settings.APP_ENV == "production",
        samesite="lax",
        max_age=local_auth.SESSION_MAX_AGE_SECONDS,
        path="/",
        domain=settings.SESSION_COOKIE_DOMAIN or None,
    )


def _clear_session_cookie(response: Response) -> None:
    response.delete_cookie(
        local_auth.SESSION_COOKIE_NAME,
        path="/",
        samesite="lax",
        domain=settings.SESSION_COOKIE_DOMAIN or None,
    )


def _login_response(user: User, csrf_token: str) -> LoginResponse:
    return LoginResponse(
        id=user.id,
        username=user.username,
        email=user.email,
        first_name=user.first_name,
        last_name=user.last_name,
        csrf_token=csrf_token,
    )


@router.post("/login", response_model=LoginResponse)
def login(body: LoginRequest, response: Response, db: SessionDep) -> LoginResponse:
    try:
        result = local_auth.login(db, username=body.username, password=body.password)
    except local_auth.RateLimitError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Try later."
        ) from exc
    except local_auth.AuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password.",
        ) from exc
    _set_session_cookie(response, result.session_token)
    return _login_response(result.user, result.session.csrf_token)


@router.get("/csrf", response_model=CsrfResponse)
def csrf(request: Request, db: SessionDep) -> CsrfResponse:
    try:
        _, session = local_auth.authenticate_session(
            db, request.cookies.get(local_auth.SESSION_COOKIE_NAME)
        )
    except local_auth.AuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated"
        ) from exc
    return CsrfResponse(csrf_token=session.csrf_token)


@router.post("/logout")
def logout(request: Request, response: Response, db: SessionDep, current_user: CurrentUser) -> dict:
    _ = current_user
    local_auth.revoke_session(db, request.cookies.get(local_auth.SESSION_COOKIE_NAME))
    _clear_session_cookie(response)
    return {"status": "ok"}


@router.post("/logout-all")
def logout_all(response: Response, db: SessionDep, current_user: CurrentUser) -> dict:
    local_auth.revoke_all_user_sessions(db, current_user)
    _clear_session_cookie(response)
    return {"status": "ok"}


@router.post("/password/change")
def change_password(
    body: PasswordChangeRequest,
    response: Response,
    db: SessionDep,
    current_user: CurrentUser,
) -> dict:
    credential = db.exec(
        select(LocalCredential).where(LocalCredential.user_id == current_user.id)
    ).first()
    if not local_auth.verify_password(body.current_password, credential):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid password.")
    try:
        local_auth.ensure_local_credential(db, current_user, body.new_password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    local_auth.revoke_all_user_sessions(db, current_user)
    _clear_session_cookie(response)
    return {"status": "ok"}


@router.post("/password/reset-request")
def reset_request(body: ResetRequest) -> dict:
    _ = body
    return {"status": "ok"}


@router.post("/password/reset-confirm")
def reset_confirm(body: ResetConfirmRequest) -> dict:
    _ = body
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid reset token.")


@router.post("/invitations/accept")
def accept_invitation(body: InvitationAcceptRequest) -> dict:
    _ = body
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid invitation token.")
