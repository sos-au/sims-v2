"""Scoped QR credential resolution and revocation endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import text
from sqlmodel import Session

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    assert_centre_access,
    require_permission,
    require_privileged_permission,
)
from app.models.qr_credential import (
    QrCredentialErrorResponse,
    QrCredentialResolveRequest,
    QrCredentialResolveResponse,
    QrCredentialRevokeRequest,
    QrCredentialRevokeResponse,
)
from app.services.audit_contract import AuditEvent, AuditEventClass, AuditSource
from app.services.audit_service import record_event
from app.services.qr_credentials import (
    QrCredentialError,
    QrCredentialNotFound,
    check_resolution_rate_limit,
    resolve_qr_credential,
    revoke_qr_credentials,
)

router = APIRouter(prefix="/qr-credentials", tags=["qr-credentials"])


def _centre_for_sevadar(db: Session, sevadar_id: str) -> str | None:
    row = db.execute(
        text(
            "SELECT sangat.centre_id FROM sevadar "
            "JOIN sangat ON sangat.id = sevadar.sangat_id "
            "WHERE sevadar.id = :sevadar_id"
        ),
        {"sevadar_id": sevadar_id},
    ).first()
    return row[0] if row else None


def _record_resolution(
    db: Session,
    *,
    credential_id: str | None,
    centre_id: str,
    actor_id: str,
    token: str,
    accepted: bool,
) -> None:
    record_event(
        db,
        AuditEvent(
            entity_type="qr_credential",
            entity_id=credential_id or "unresolved",
            action=("qr_credential.resolve" if accepted else "qr_credential.resolve_rejected"),
            actor_id=actor_id,
            event_class=AuditEventClass.ACCESS_ACTIVITY,
            source=AuditSource.API,
            centre_id=centre_id,
            field="token",
            new_value=token,
            reason="accepted" if accepted else "rejected",
        ),
    )


@router.post(
    "/resolve",
    response_model=QrCredentialResolveResponse,
    responses={
        403: {"model": QrCredentialErrorResponse},
        404: {"model": QrCredentialErrorResponse},
        429: {"model": QrCredentialErrorResponse},
        422: {"model": QrCredentialErrorResponse},
    },
    dependencies=[Depends(require_permission("sevadar.read"))],
)
def resolve_qr(
    *,
    request: Request,
    response: Response,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    body: QrCredentialResolveRequest,
) -> QrCredentialResolveResponse:
    """Resolve an opaque or legacy token without returning profile data."""
    response.headers["Cache-Control"] = "no-store"
    if request.query_params:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="QR tokens must be sent in the request body",
            headers={"Cache-Control": "no-store"},
        )
    if (
        db.execute(
            text("SELECT 1 FROM centre WHERE id = :centre_id"), {"centre_id": body.centre_id}
        ).first()
        is None
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Centre not found",
            headers={"Cache-Control": "no-store"},
        )
    assert_centre_access(access, body.centre_id)
    if "sevadar.read" not in access.permissions_for(body.centre_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Requires permission: sevadar.read",
            headers={"Cache-Control": "no-store"},
        )
    try:
        check_resolution_rate_limit(
            db,
            actor_id=current_user.id,
            centre_id=body.centre_id,
        )
    except QrCredentialError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
            headers={"Cache-Control": "no-store"},
        ) from exc

    credential = resolve_qr_credential(
        db,
        token=body.token,
        centre_id=body.centre_id,
        actor_id=current_user.id,
    )
    _record_resolution(
        db,
        credential_id=credential.id if credential else None,
        centre_id=body.centre_id,
        actor_id=current_user.id,
        token=body.token,
        accepted=credential is not None,
    )
    db.commit()
    if credential is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="QR credential not found",
            headers={"Cache-Control": "no-store"},
        )
    return QrCredentialResolveResponse(
        credential_id=credential.id,
        sevadar_id=credential.sevadar_id,
        centre_id=credential.centre_id,
        kind=credential.kind,
        expires_at=credential.expires_at,
    )


@router.post(
    "/{sevadar_id}/revoke",
    response_model=QrCredentialRevokeResponse,
    responses={
        403: {"model": QrCredentialErrorResponse},
        404: {"model": QrCredentialErrorResponse},
        409: {"model": QrCredentialErrorResponse},
        422: {"model": QrCredentialErrorResponse},
    },
    dependencies=[Depends(require_privileged_permission("qr_credential.write"))],
)
def revoke_qr(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    body: QrCredentialRevokeRequest,
) -> QrCredentialRevokeResponse:
    centre_id = _centre_for_sevadar(db, sevadar_id)
    if centre_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    assert_centre_access(access, centre_id)
    if "qr_credential.write" not in access.permissions_for(centre_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Requires permission: qr_credential.write",
        )
    try:
        count = revoke_qr_credentials(
            db,
            sevadar_id=sevadar_id,
            actor_id=current_user.id,
            reason=body.reason,
        )
    except QrCredentialNotFound as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except QrCredentialError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    db.commit()
    return QrCredentialRevokeResponse(revoked_count=count)
