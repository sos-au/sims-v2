"""Local authentication routes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response, status
from sqlmodel import Field, SQLModel, select

from app.api.deps import CurrentAuthSession, CurrentUser, CurrentUserAllowRestricted, SessionDep
from app.core.config import settings
from app.models.mfa import (
    MfaChallengeRequest,
    MfaEnrolBegin,
    MfaEnrolBeginRequest,
    MfaEnrolConfirm,
    MfaEnrolConfirmResponse,
    MfaFactor,
    MfaStatusResponse,
)
from app.models.user import LocalCredential, User
from app.services import audit_service, local_auth, mfa_totp

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(SQLModel):
    username: str = Field(min_length=3, max_length=255)
    password: str = Field(max_length=1024)


class LoginResponse(SQLModel):
    id: str
    username: str
    email: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    csrf_token: str
    password_change_required: bool = False


class CsrfResponse(SQLModel):
    csrf_token: str


class PasswordChangeRequest(SQLModel):
    current_password: str
    new_password: str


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


def _login_response(user: User, csrf_token: str, password_change_required: bool) -> LoginResponse:
    return LoginResponse(
        id=user.id,
        username=user.username,
        email=user.email,
        first_name=user.first_name,
        last_name=user.last_name,
        csrf_token=csrf_token,
        password_change_required=password_change_required,
    )


@router.post("/login", response_model=LoginResponse)
def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: SessionDep,
) -> LoginResponse:
    try:
        result = local_auth.login(
            db,
            username=body.username,
            password=body.password,
            source_fingerprint=local_auth.source_fingerprint_from_request(request),
        )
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
    return _login_response(
        result.user, result.session.csrf_token, result.password_change_required
    )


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
def logout(
    request: Request,
    response: Response,
    db: SessionDep,
    current_user: CurrentUserAllowRestricted,
) -> dict:
    # Recorded before revoke_session's own commit so the audit row lands in
    # the same transaction as the session revocation.
    audit_service.record_registered(
        db,
        action="auth.logout",
        entity_type="user",
        entity_id=current_user.id,
        actor_id=current_user.id,
        field="session",
        old_value="active",
        new_value="revoked",
        reason="manual_revoke",
    )
    local_auth.revoke_session(db, request.cookies.get(local_auth.SESSION_COOKIE_NAME))
    _clear_session_cookie(response)
    return {"status": "ok"}


@router.post("/logout-all")
def logout_all(
    response: Response, db: SessionDep, current_user: CurrentUserAllowRestricted
) -> dict:
    audit_service.record_registered(
        db,
        action="auth.logout",
        entity_type="user",
        entity_id=current_user.id,
        actor_id=current_user.id,
        field="session",
        old_value="active",
        new_value="revoked_all",
        reason="manual_revoke",
    )
    local_auth.revoke_all_user_sessions(db, current_user)
    _clear_session_cookie(response)
    return {"status": "ok"}


@router.post("/password/change")
def change_password(
    body: PasswordChangeRequest,
    response: Response,
    db: SessionDep,
    current_user: CurrentUserAllowRestricted,
) -> dict:
    credential = db.exec(
        select(LocalCredential).where(LocalCredential.user_id == current_user.id)
    ).first()
    if not local_auth.verify_password(body.current_password, credential):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid password.")
    try:
        local_auth.ensure_local_credential(db, current_user, body.new_password)
        credential = db.exec(
            select(LocalCredential).where(LocalCredential.user_id == current_user.id)
        ).one()
        credential.force_change = False
        db.add(credential)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    audit_service.record_registered(
        db,
        action="user.password_self_change",
        entity_type="user",
        entity_id=current_user.id,
        actor_id=current_user.id,
        field="local_credential",
        old_value=None,
        new_value="changed",
    )
    # ensure_local_credential does not commit; revoke_all commits credential
    # + audit row + security-version bump together.
    local_auth.revoke_all_user_sessions(db, current_user)
    _clear_session_cookie(response)
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# MFA / TOTP (Plan 16 Package 1)
# ---------------------------------------------------------------------------


@router.get("/mfa/status", response_model=MfaStatusResponse)
def mfa_status(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    auth_session: CurrentAuthSession,
) -> MfaStatusResponse:
    factor = mfa_totp.active_confirmed_factor(db, current_user.id)
    pending_factor = db.exec(
        select(MfaFactor).where(
            MfaFactor.user_id == current_user.id,
            MfaFactor.confirmed_at.is_(None),
            MfaFactor.disabled_at.is_(None),
        )
    ).first()
    return MfaStatusResponse(
        enrolled=factor is not None or pending_factor is not None,
        confirmed=factor is not None,
        assurance_level=(
            mfa_totp.ASSURANCE_TOTP
            if mfa_totp.has_totp_assurance(auth_session)
            else mfa_totp.ASSURANCE_PASSWORD
        ),
    )


@router.post("/mfa/enrol/begin", response_model=MfaEnrolBegin)
def mfa_enrol_begin(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    auth_session: CurrentAuthSession,
    response: Response,
    body: MfaEnrolBeginRequest | None = None,
) -> MfaEnrolBegin:
    response.headers["Cache-Control"] = "no-store"
    payload = body or MfaEnrolBeginRequest()
    try:
        result = mfa_totp.begin_enrol(
            db,
            current_user,
            session=auth_session,
            current_code=payload.current_code,
        )
    except mfa_totp.MfaError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return MfaEnrolBegin(
        secret=result.secret,
        otpauth_uri=result.otpauth_uri,
        factor_id=result.factor.id,
    )


@router.post("/mfa/enrol/confirm", response_model=MfaEnrolConfirmResponse)
def mfa_enrol_confirm(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    body: MfaEnrolConfirm,
    response: Response,
) -> MfaEnrolConfirmResponse:
    response.headers["Cache-Control"] = "no-store"
    try:
        result = mfa_totp.confirm_enrol(db, current_user, code=body.code)
    except mfa_totp.MfaError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return MfaEnrolConfirmResponse(
        factor_id=result.factor.id,
        recovery_codes=result.recovery_codes,
    )


@router.post("/mfa/challenge", response_model=MfaStatusResponse)
def mfa_challenge(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    auth_session: CurrentAuthSession,
    body: MfaChallengeRequest,
    response: Response,
) -> MfaStatusResponse:
    response.headers["Cache-Control"] = "no-store"
    try:
        elevated = mfa_totp.elevate_session(db, auth_session, current_user, code=body.code)
    except mfa_totp.MfaError as exc:
        detail = (
            "replay"
            if str(exc) == "replay"
            else "too many attempts"
            if str(exc) == "too many attempts"
            else "invalid code"
        )
        code_status = (
            status.HTTP_429_TOO_MANY_REQUESTS
            if str(exc) == "too many attempts"
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(status_code=code_status, detail=detail) from exc
    factor = mfa_totp.active_confirmed_factor(db, current_user.id)
    return MfaStatusResponse(
        enrolled=True,
        confirmed=factor is not None,
        assurance_level=(
            mfa_totp.ASSURANCE_TOTP
            if mfa_totp.has_totp_assurance(elevated)
            else mfa_totp.ASSURANCE_PASSWORD
        ),
    )
