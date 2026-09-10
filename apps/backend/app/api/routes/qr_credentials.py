"""Scoped QR credential resolution and revocation endpoints."""

from datetime import datetime
from typing import NoReturn

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlmodel import Session, select

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    assert_centre_access,
    require_permission,
    require_privileged_permission,
)
from app.api.routes.attendance import (
    _api_utc,
    _attendance_record,
    _event_values,
    _open_attendance_row,
    get_sevadar_status,
    lock_active_sevadar,
    record_qr_attendance,
)
from app.core.time import centre_timezone, centre_today
from app.models.attendance import AttendanceCreate, AttendanceRecord
from app.models.check_in import (
    CheckInPersonRead,
    QrCheckInPreviewResponse,
)
from app.models.qr_credential import (
    QrCredential,
    QrCredentialCheckInRequest,
    QrCredentialErrorResponse,
    QrCredentialPreviewRequest,
    QrCredentialResolveRequest,
    QrCredentialResolveResponse,
    QrCredentialRevokeRequest,
    QrCredentialRevokeResponse,
)
from app.services.audit_service import record_registered
from app.services.check_in_policy import evaluate_check_in_gates
from app.services.files import photo_url
from app.services.identifiers import current_human_references
from app.services.qr_credentials import (
    QrCredentialError,
    QrCredentialNotFound,
    check_actor_resolution_rate_limit,
    check_resolution_rate_limit,
    digest_token,
    resolve_qr_credential,
    revoke_qr_credentials,
)

router = APIRouter(prefix="/qr-credentials", tags=["qr-credentials"])


def _preview_credential(
    db: Session, *, token: str, access: CurrentAccess, actor_id: str
) -> tuple[QrCredential, str] | None:
    """Resolve a token for preview at home or an accessible placement centre."""
    from app.services.sevadar_centre import has_active_placement, sevadar_home_centre_id

    candidates = db.exec(
        select(QrCredential).where(QrCredential.token_digest == digest_token(token))
    ).all()
    for candidate in candidates:
        home = sevadar_home_centre_id(db, candidate.sevadar_id) or candidate.centre_id
        centres: list[str] = [home]
        placement_rows = db.execute(
            text(
                "SELECT centre_id FROM sevadar_operational_placement "
                "WHERE sevadar_id = :sid AND status = 'ACTIVE'"
            ),
            {"sid": candidate.sevadar_id},
        ).all()
        centres.extend(cid for (cid,) in placement_rows if cid not in centres)
        for centre_id in centres:
            if not access.can_access_centre(centre_id):
                continue
            if "sevadar.read" not in access.permissions_for(centre_id):
                continue
            # Prefer centres where placement/home actually allows resolve
            if centre_id != home and not has_active_placement(
                db, sevadar_id=candidate.sevadar_id, centre_id=centre_id
            ):
                continue
            credential = resolve_qr_credential(
                db,
                token=token,
                centre_id=centre_id,
                actor_id=actor_id,
                allow_inactive_sevadar=True,
            )
            if credential is not None:
                return credential, centre_id
    return None


def _preview_person(db: Session, sevadar_id: str) -> CheckInPersonRead:
    row = db.execute(
        text(
            "SELECT s.simsv1_sevadar_id, s.simsv1_card_id, m.first_name, m.last_name, "
            "m.preferred_name, s.photo_file_id FROM sevadar s JOIN sangat m ON m.id = s.sangat_id "
            "WHERE s.id = :sid"
        ),
        {"sid": sevadar_id},
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    preferred = (row.preferred_name or "").strip()
    name = preferred or " ".join(part for part in (row.first_name, row.last_name) if part).strip()
    references = current_human_references(
        db,
        entity_type="sevadar",
        entity_uuids=[sevadar_id],
    )
    return CheckInPersonRead(
        display_name=name or "Unnamed sevadar",
        human_ref=references.get(sevadar_id),
        simsv1_sevadar_id=row.simsv1_sevadar_id,
        simsv1_card_id=row.simsv1_card_id,
        photo_url=photo_url(row.photo_file_id),
    )


def _attendance_status(
    db: Session, *, sevadar_id: str, centre_id: str
) -> tuple[str, datetime | None]:
    # Use the authorised ops centre only for the local business day. A session
    # may belong to a placement centre, so do not filter rows by that centre.
    today = centre_today(db, centre_id)
    row = db.execute(
        text(
            "SELECT event_time, end_time FROM sevadar_attendance "
            "WHERE sevadar_id = :sid AND business_day = :today AND deleted_at IS NULL "
            "ORDER BY event_time DESC LIMIT 1"
        ),
        {"sid": sevadar_id, "today": today},
    ).first()
    if row is None:
        return "NONE", None
    if row.end_time is None:
        return "CHECKED_IN", _api_utc(row.event_time)
    return "CHECKED_OUT", None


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
    centre_id: str | None,
    actor_id: str,
    token: str,
    accepted: bool,
    reason: str | None = None,
    action: str | None = None,
) -> None:
    audit_kwargs = {
        "entity_type": "qr_credential",
        "entity_id": credential_id or "unresolved",
        "actor_id": actor_id,
        "centre_id": centre_id,
        "field": "token",
        "new_value": token,
        "reason": reason or ("accepted" if accepted else "rejected"),
    }
    if action is not None:
        record_registered(db, action=action, **audit_kwargs)
    elif accepted:
        record_registered(db, action="qr_credential.resolve", **audit_kwargs)
    else:
        record_registered(db, action="qr_credential.resolve_rejected", **audit_kwargs)


def _reject_qr_checkout(
    db: Session,
    *,
    credential_id: str | None,
    centre_id: str,
    actor_id: str,
    token: str,
    reason: str,
    detail: object,
    response_status: int = status.HTTP_409_CONFLICT,
    response_headers: dict[str, str] | None = None,
) -> NoReturn:
    db.rollback()
    _record_resolution(
        db,
        credential_id=credential_id,
        centre_id=centre_id,
        actor_id=actor_id,
        token=token,
        accepted=False,
        reason=reason,
    )
    db.commit()
    raise HTTPException(
        status_code=response_status,
        detail=detail,
        headers={**(response_headers or {}), "Cache-Control": "no-store"},
    )


@router.post(
    "/resolve",
    response_model=QrCredentialResolveResponse,
    responses={
        400: {"model": QrCredentialErrorResponse},
        403: {"model": QrCredentialErrorResponse},
        404: {"model": QrCredentialErrorResponse},
        429: {"model": QrCredentialErrorResponse},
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
            status_code=status.HTTP_400_BAD_REQUEST,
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
    "/preview",
    response_model=QrCheckInPreviewResponse,
    responses={
        400: {"model": QrCredentialErrorResponse},
        403: {"model": QrCredentialErrorResponse},
        404: {"model": QrCredentialErrorResponse},
        429: {"model": QrCredentialErrorResponse},
    },
    dependencies=[Depends(require_permission("sevadar.read"))],
)
def preview_qr(
    *,
    request: Request,
    response: Response,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    body: QrCredentialPreviewRequest,
) -> QrCheckInPreviewResponse:
    """Resolve a token-only deep link into the authorised check-in preview."""
    response.headers["Cache-Control"] = "no-store"
    if request.query_params:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="QR tokens must be sent in the request body",
            headers={"Cache-Control": "no-store"},
        )
    try:
        check_actor_resolution_rate_limit(db, actor_id=current_user.id)
    except QrCredentialError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
            headers={"Cache-Control": "no-store"},
        ) from exc
    resolved = _preview_credential(
        db,
        token=body.token,
        access=access,
        actor_id=current_user.id,
    )
    if resolved is None:
        _record_resolution(
            db,
            credential_id=None,
            centre_id=None,
            actor_id=current_user.id,
            token=body.token,
            accepted=False,
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="QR credential not found",
            headers={"Cache-Control": "no-store"},
        )
    credential, operational_centre_id = resolved
    try:
        check_resolution_rate_limit(
            db,
            actor_id=current_user.id,
            centre_id=operational_centre_id,
        )
    except QrCredentialError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
            headers={"Cache-Control": "no-store"},
        ) from exc
    gates, pool_seva = evaluate_check_in_gates(
        db,
        centre_id=operational_centre_id,
        sevadar_id=credential.sevadar_id,
    )
    person_status = get_sevadar_status(db, credential.sevadar_id)
    if person_status is None:
        _record_resolution(
            db,
            credential_id=credential.id,
            centre_id=operational_centre_id,
            actor_id=current_user.id,
            token=body.token,
            accepted=False,
            reason="sevadar_not_found",
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sevadar not found",
            headers={"Cache-Control": "no-store"},
        )
    attendance_status, attendance_started_at = _attendance_status(
        db,
        sevadar_id=credential.sevadar_id,
        centre_id=operational_centre_id,
    )
    blocked_reason = (
        "Sevadar is blocked"
        if person_status == "Blocked"
        else "Sevadar is not active"
        if person_status != "Active"
        else None
    )
    _record_resolution(
        db,
        credential_id=credential.id,
        centre_id=operational_centre_id,
        actor_id=current_user.id,
        token=body.token,
        accepted=True,
        action="qr_credential.preview",
    )
    db.commit()
    return QrCheckInPreviewResponse(
        person=_preview_person(db, credential.sevadar_id),
        centre_id=operational_centre_id,
        credential_kind=credential.kind,
        credential_expires_at=credential.expires_at,
        attendance_status=attendance_status,
        attendance_started_at=attendance_started_at,
        person_status=person_status,
        blocked_reason=blocked_reason,
        gates=gates,
        can_check_in=person_status == "Active" and not any(gate.blocks_check_in for gate in gates),
        pool_seva=pool_seva,
        centre_timezone=centre_timezone(db, operational_centre_id).key,
    )


@router.post(
    "/check-in",
    response_model=AttendanceRecord,
    status_code=status.HTTP_201_CREATED,
    responses={
        400: {"model": QrCredentialErrorResponse},
        403: {"model": QrCredentialErrorResponse},
        404: {"model": QrCredentialErrorResponse},
        409: {"model": QrCredentialErrorResponse},
        422: {"model": QrCredentialErrorResponse},
        429: {"model": QrCredentialErrorResponse},
    },
    dependencies=[Depends(require_permission("attendance.write"))],
)
def check_in_qr(
    *,
    request: Request,
    response: Response,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    body: QrCredentialCheckInRequest,
) -> AttendanceRecord:
    """Resolve, confirm and record one QR attendance event."""
    response.headers["Cache-Control"] = "no-store"
    if request.query_params:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="QR tokens must be sent in the request body",
            headers={"Cache-Control": "no-store"},
        )
    if (
        db.execute(
            text("SELECT 1 FROM centre WHERE id = :centre_id"),
            {"centre_id": body.centre_id},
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
    if body.seva_area_id is not None and (
        db.execute(
            text("SELECT 1 FROM seva_area WHERE id = :area_id"),
            {"area_id": body.seva_area_id},
        ).first()
        is None
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Seva area not found",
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

    try:
        credential = resolve_qr_credential(
            db,
            token=body.token,
            centre_id=body.centre_id,
            actor_id=current_user.id,
        )
        if credential is not None:
            lock_active_sevadar(db, credential.sevadar_id)
            credential = resolve_qr_credential(
                db,
                token=body.token,
                centre_id=body.centre_id,
                actor_id=current_user.id,
                lock=True,
            )
        _record_resolution(
            db,
            credential_id=credential.id if credential else None,
            centre_id=body.centre_id,
            actor_id=current_user.id,
            token=body.token,
            accepted=credential is not None,
        )
        db.flush()
    except OperationalError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Check-in is busy; retry",
            headers={"Cache-Control": "no-store"},
        ) from exc
    if credential is None:
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="QR credential not found",
            headers={"Cache-Control": "no-store"},
        )

    try:
        return record_qr_attendance(
            db=db,
            current_user=current_user,
            access=access,
            sevadar_id=credential.sevadar_id,
            body=AttendanceCreate(seva_area_id=body.seva_area_id, centre_id=body.centre_id),
            card_reference=credential.id,
        )
    except HTTPException as exc:
        db.rollback()
        _record_resolution(
            db,
            credential_id=credential.id,
            centre_id=body.centre_id,
            actor_id=current_user.id,
            token=body.token,
            accepted=False,
            reason="check_in_rejected",
        )
        db.commit()
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.detail,
            headers={**(exc.headers or {}), "Cache-Control": "no-store"},
        ) from exc
    except IntegrityError as exc:
        db.rollback()
        _record_resolution(
            db,
            credential_id=credential.id,
            centre_id=body.centre_id,
            actor_id=current_user.id,
            token=body.token,
            accepted=False,
            reason="check_in_failed",
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Could not record QR check-in",
            headers={"Cache-Control": "no-store"},
        ) from exc
    except OperationalError as exc:
        db.rollback()
        _record_resolution(
            db,
            credential_id=credential.id,
            centre_id=body.centre_id,
            actor_id=current_user.id,
            token=body.token,
            accepted=False,
            reason="check_in_failed",
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Check-in is busy; retry",
            headers={"Cache-Control": "no-store"},
        ) from exc


@router.post(
    "/check-out",
    response_model=AttendanceRecord,
    responses={
        400: {"model": QrCredentialErrorResponse},
        403: {"model": QrCredentialErrorResponse},
        404: {"model": QrCredentialErrorResponse},
        409: {"model": QrCredentialErrorResponse},
        422: {"model": QrCredentialErrorResponse},
        429: {"model": QrCredentialErrorResponse},
    },
    dependencies=[Depends(require_permission("attendance.write"))],
)
def check_out_qr(
    *,
    request: Request,
    response: Response,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    body: QrCredentialCheckInRequest,
) -> AttendanceRecord:
    """Resolve a QR credential and close its latest open attendance session."""
    response.headers["Cache-Control"] = "no-store"
    if request.query_params:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="QR tokens must be sent in the request body",
            headers={"Cache-Control": "no-store"},
        )
    if (
        db.execute(
            text("SELECT 1 FROM centre WHERE id = :centre_id"),
            {"centre_id": body.centre_id},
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
    credential: QrCredential | None = None
    try:
        check_resolution_rate_limit(
            db,
            actor_id=current_user.id,
            centre_id=body.centre_id,
        )
        credential = resolve_qr_credential(
            db,
            token=body.token,
            centre_id=body.centre_id,
            actor_id=current_user.id,
        )
        if credential is not None:
            lock_active_sevadar(db, credential.sevadar_id)
            credential = resolve_qr_credential(
                db,
                token=body.token,
                centre_id=body.centre_id,
                actor_id=current_user.id,
                lock=True,
            )
    except QrCredentialError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
            headers={"Cache-Control": "no-store"},
        ) from exc
    except OperationalError:
        _reject_qr_checkout(
            db,
            credential_id=credential.id if credential else None,
            centre_id=body.centre_id,
            actor_id=current_user.id,
            token=body.token,
            reason="check_out_failed",
            detail="Check-out is busy; retry",
        )
    except HTTPException as exc:
        _reject_qr_checkout(
            db,
            credential_id=credential.id if credential else None,
            centre_id=body.centre_id,
            actor_id=current_user.id,
            token=body.token,
            reason="check_out_rejected",
            detail=exc.detail,
            response_status=exc.status_code,
            response_headers=exc.headers,
        )
    if credential is None:
        _record_resolution(
            db,
            credential_id=None,
            centre_id=body.centre_id,
            actor_id=current_user.id,
            token=body.token,
            accepted=False,
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="QR credential not found",
            headers={"Cache-Control": "no-store"},
        )

    try:
        # The explicitly authorised centre anchors today's business day until
        # the open row resolves; the row's centre owns the session thereafter.
        business_day = centre_today(db, body.centre_id)
        row = _open_attendance_row(
            db,
            sevadar_id=credential.sevadar_id,
            business_day=business_day,
        )
        if row is not None:
            assert_centre_access(access, row.centre_id)
            centre_tz = centre_timezone(db, row.centre_id)
            now_local, now_utc, _ = _event_values(datetime.now(centre_tz), centre_tz)
    except OperationalError:
        _reject_qr_checkout(
            db,
            credential_id=credential.id,
            centre_id=body.centre_id,
            actor_id=current_user.id,
            token=body.token,
            reason="check_out_failed",
            detail="Check-out is busy; retry",
        )
    except HTTPException as exc:
        _reject_qr_checkout(
            db,
            credential_id=credential.id,
            centre_id=body.centre_id,
            actor_id=current_user.id,
            token=body.token,
            reason="check_out_rejected",
            detail=exc.detail,
            response_status=exc.status_code,
            response_headers=exc.headers,
        )
    if row is None:
        _reject_qr_checkout(
            db,
            credential_id=credential.id,
            centre_id=body.centre_id,
            actor_id=current_user.id,
            token=body.token,
            reason="check_out_rejected",
            detail="No open check-in for today",
        )

    try:
        update_result = db.execute(
            text(
                "UPDATE sevadar_attendance SET end_time = :now, event_end_time = :event_end_time, "
                "updated_at = CURRENT_TIMESTAMP, updated_by = :uid "
                "WHERE id = :id AND end_time IS NULL"
            ),
            {
                "now": now_local,
                "event_end_time": now_utc,
                "uid": current_user.id,
                "id": row.id,
            },
        )
    except OperationalError:
        _reject_qr_checkout(
            db,
            credential_id=credential.id,
            centre_id=body.centre_id,
            actor_id=current_user.id,
            token=body.token,
            reason="check_out_failed",
            detail="Check-out is busy; retry",
        )
    if update_result.rowcount != 1:
        _reject_qr_checkout(
            db,
            credential_id=credential.id,
            centre_id=body.centre_id,
            actor_id=current_user.id,
            token=body.token,
            reason="check_out_rejected",
            detail="No open check-in for today",
        )
    record_registered(
        db,
        action="attendance.checkout",
        entity_type="sevadar_attendance",
        entity_id=row.id,
        actor_id=current_user.id,
        centre_id=row.centre_id,
        field="end_time",
        old_value=None,
        new_value=now_local,
    )
    _record_resolution(
        db,
        credential_id=credential.id,
        centre_id=body.centre_id,
        actor_id=current_user.id,
        token=body.token,
        accepted=True,
        action="qr_credential.check_out",
    )
    db.commit()
    return _attendance_record(db, row.id)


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
