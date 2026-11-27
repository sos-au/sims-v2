"""Scoped QR credential resolution and revocation endpoints."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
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
)
from app.api.routes.attendance import (
    _api_utc,
    _attendance_record,
    _event_values,
    _open_attendance_row,
    get_sevadar_status,
    lock_active_sevadar,
    record_qr_attendance,
    sevadar_details_visible,
)
from app.core.time import centre_timezone, centre_today
from app.models.attendance import AttendanceCreate, AttendanceRecord, AttendanceSource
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
)
from app.services.audit_service import record_registered
from app.services.card_messages import refusal
from app.services.check_in_policy import evaluate_check_in_gates
from app.services.files import photo_url
from app.services.identifiers import current_human_references
from app.services.qr_credentials import (
    QrCredentialError,
    check_actor_resolution_rate_limit,
    check_resolution_rate_limit,
    inactive_code_message,
    resolve_qr_credential,
)

router = APIRouter(prefix="/qr-credentials", tags=["qr-credentials"])


SCAN_ACTION = "Scan QR code"
CHECK_IN_ACTION = "Check in"
CHECK_OUT_ACTION = "Check out"
NO_STORE = {"Cache-Control": "no-store"}
NO_OPEN_CHECK_IN = refusal(
    CHECK_OUT_ACTION,
    "this sevadar has no open check-in today",
    "Check the sevadar in first, then try again.",
)


def _plain_error(status_code: int, action: str, reason: str, fix: str) -> HTTPException:
    return HTTPException(
        status_code=status_code, detail=refusal(action, reason, fix), headers=dict(NO_STORE)
    )


def _centre_not_found(action: str) -> HTTPException:
    return _plain_error(
        status.HTTP_404_NOT_FOUND,
        action,
        "the centre you chose does not exist in SIMS",
        "Choose a centre from the list, then try again.",
    )


def _no_lookup_permission(action: str) -> HTTPException:
    return _plain_error(
        status.HTTP_403_FORBIDDEN,
        action,
        "your role does not allow you to look up sevadars at this centre",
        "Ask your administrator for access, then try again.",
    )


def _sevadar_not_found() -> HTTPException:
    return _plain_error(
        status.HTTP_404_NOT_FOUND,
        SCAN_ACTION,
        "SIMS cannot find the sevadar linked to this QR code",
        "Find the sevadar by name, then try again.",
    )


def _too_many_scans(action: str) -> HTTPException:
    return _plain_error(
        status.HTTP_429_TOO_MANY_REQUESTS,
        action,
        "too many QR codes were scanned in a short time",
        "Wait one minute, then try again.",
    )


def _busy(action: str) -> HTTPException:
    return _plain_error(
        status.HTTP_409_CONFLICT,
        action,
        "SIMS is busy with another request",
        "Wait a few seconds, then try again.",
    )


def _unknown_code_error(
    db: Session,
    *,
    token: str,
    centre_ids: list[str],
    action: str,
    allow_inactive_sevadar: bool = False,
) -> HTTPException:
    """410 with the approved scan message for a closed card's code, else the plain 404."""
    for centre_id in centre_ids:
        message = inactive_code_message(
            db, token=token, centre_id=centre_id, allow_inactive_sevadar=allow_inactive_sevadar
        )
        if message is not None:
            return HTTPException(
                status_code=status.HTTP_410_GONE, detail=message, headers=dict(NO_STORE)
            )
    return _plain_error(
        status.HTTP_404_NOT_FOUND,
        action,
        "SIMS does not recognise this QR code",
        "Ask the sevadar for their current card, or find the sevadar by name, then try again.",
    )


def _can_look_up(access: CurrentAccess, centre_id: str) -> bool:
    return bool({"sevadar.read", "attendance.qr"} & access.permissions_for(centre_id))


def _require_centre_and_lookup(
    db: Session, access: CurrentAccess, centre_id: str, action: str
) -> None:
    if (
        db.execute(
            text("SELECT 1 FROM centre WHERE id = :centre_id"), {"centre_id": centre_id}
        ).first()
        is None
    ):
        raise _centre_not_found(action)
    assert_centre_access(access, centre_id)
    if not _can_look_up(access, centre_id):
        raise _no_lookup_permission(action)


def _preview_centres(db: Session, candidate: QrCredential, access: CurrentAccess) -> list[str]:
    """Centres where the caller may preview this credential's sevadar."""
    from app.services.sevadar_centre import has_active_placement, sevadar_home_centre_id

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
    allowed: list[str] = []
    for centre_id in centres:
        if not access.can_access_centre(centre_id):
            continue
        if not _can_look_up(access, centre_id):
            continue
        # Prefer centres where placement/home actually allows resolve
        if centre_id != home and not has_active_placement(
            db, sevadar_id=candidate.sevadar_id, centre_id=centre_id
        ):
            continue
        allowed.append(centre_id)
    return allowed


def _preview_candidate_centres(db: Session, *, token: str, access: CurrentAccess) -> list[str]:
    candidates = db.exec(select(QrCredential).where(QrCredential.id_qr_code == token)).all()
    return [cid for candidate in candidates for cid in _preview_centres(db, candidate, access)]


def _preview_credential(
    db: Session, *, token: str, access: CurrentAccess, actor_id: str
) -> tuple[QrCredential, str] | None:
    """Resolve a token for preview at home or an accessible placement centre."""
    for centre_id in _preview_candidate_centres(db, token=token, access=access):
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
            "SELECT s.simsv1_sevadar_id, s.card_id, m.first_name, m.last_name, "
            "m.preferred_name, s.photo_file_id FROM sevadar s JOIN sangat m ON m.id = s.sangat_id "
            "WHERE s.id = :sid"
        ),
        {"sid": sevadar_id},
    ).first()
    if row is None:
        raise _sevadar_not_found()
    preferred = (row.preferred_name or "").strip()
    full_name = " ".join(part for part in (row.first_name, row.last_name) if part).strip()
    name = full_name or preferred
    references = current_human_references(
        db,
        entity_type="sevadar",
        entity_uuids=[sevadar_id],
    )
    return CheckInPersonRead(
        display_name=name or "Unnamed sevadar",
        human_ref=references.get(sevadar_id),
        simsv1_sevadar_id=row.simsv1_sevadar_id,
        card_id=row.card_id,
        photo_url=photo_url(row.photo_file_id, "profile"),
    )


def _attendance_status(
    db: Session, *, sevadar_id: str, centre_id: str
) -> tuple[str, datetime | None]:
    # Use the authorised ops centre only for the local business day. A session
    # may belong to a placement centre, so do not filter rows by that centre.
    # Imported v1 rows are history, so they never set today's live status.
    today = centre_today(db, centre_id)
    row = db.execute(
        text(
            "SELECT event_time, end_time FROM sevadar_attendance "
            "WHERE sevadar_id = :sid AND business_day = :today AND deleted_at IS NULL "
            "AND source <> :legacy ORDER BY event_time DESC LIMIT 1"
        ),
        {"sid": sevadar_id, "today": today, "legacy": AttendanceSource.LEGACY.value},
    ).first()
    if row is None:
        return "NONE", None
    if row.end_time is None:
        return "CHECKED_IN", _api_utc(row.event_time)
    return "CHECKED_OUT", None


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


@contextmanager
def _qr_checkout_rejection_handler(
    db: Session,
    *,
    credential_id: Callable[[], str | None],
    centre_id: str,
    actor_id: str,
    token: str,
) -> Iterator[None]:
    try:
        yield
    except OperationalError:
        _reject_qr_checkout(
            db,
            credential_id=credential_id(),
            centre_id=centre_id,
            actor_id=actor_id,
            token=token,
            reason="check_out_failed",
            detail=_busy(CHECK_OUT_ACTION).detail,
        )
    except HTTPException as exc:
        _reject_qr_checkout(
            db,
            credential_id=credential_id(),
            centre_id=centre_id,
            actor_id=actor_id,
            token=token,
            reason="check_out_rejected",
            detail=exc.detail,
            response_status=exc.status_code,
            response_headers=exc.headers,
        )


@router.post(
    "/resolve",
    response_model=QrCredentialResolveResponse,
    responses={
        400: {"model": QrCredentialErrorResponse},
        403: {"model": QrCredentialErrorResponse},
        404: {"model": QrCredentialErrorResponse},
        410: {"model": QrCredentialErrorResponse},
        429: {"model": QrCredentialErrorResponse},
    },
    dependencies=[Depends(require_permission("sevadar.read", "attendance.qr"))],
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
    _require_centre_and_lookup(db, access, body.centre_id, SCAN_ACTION)
    try:
        check_resolution_rate_limit(
            db,
            actor_id=current_user.id,
            centre_id=body.centre_id,
        )
    except QrCredentialError as exc:
        raise _too_many_scans(SCAN_ACTION) from exc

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
        raise _unknown_code_error(
            db, token=body.token, centre_ids=[body.centre_id], action=SCAN_ACTION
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
        410: {"model": QrCredentialErrorResponse},
        429: {"model": QrCredentialErrorResponse},
    },
    dependencies=[Depends(require_permission("sevadar.read", "attendance.qr"))],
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
        raise _too_many_scans(SCAN_ACTION) from exc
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
        raise _unknown_code_error(
            db,
            token=body.token,
            centre_ids=_preview_candidate_centres(db, token=body.token, access=access),
            action=SCAN_ACTION,
            allow_inactive_sevadar=True,
        )
    credential, operational_centre_id = resolved
    try:
        check_resolution_rate_limit(
            db,
            actor_id=current_user.id,
            centre_id=operational_centre_id,
        )
    except QrCredentialError as exc:
        raise _too_many_scans(SCAN_ACTION) from exc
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
        raise _sevadar_not_found()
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
        410: {"model": QrCredentialErrorResponse},
        409: {"model": QrCredentialErrorResponse},
        422: {"model": QrCredentialErrorResponse},
        429: {"model": QrCredentialErrorResponse},
    },
    dependencies=[Depends(require_permission("attendance.qr"))],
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
    _require_centre_and_lookup(db, access, body.centre_id, CHECK_IN_ACTION)
    if body.seva_area_id is not None and (
        db.execute(
            text("SELECT 1 FROM seva_area WHERE id = :area_id"),
            {"area_id": body.seva_area_id},
        ).first()
        is None
    ):
        raise _plain_error(
            status.HTTP_404_NOT_FOUND,
            CHECK_IN_ACTION,
            "the seva area you chose does not exist in SIMS",
            "Choose a seva area from the list, then try again.",
        )
    try:
        check_resolution_rate_limit(
            db,
            actor_id=current_user.id,
            centre_id=body.centre_id,
        )
    except QrCredentialError as exc:
        raise _too_many_scans(CHECK_IN_ACTION) from exc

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
        raise _busy(CHECK_IN_ACTION) from exc
    if credential is None:
        db.commit()
        raise _unknown_code_error(
            db, token=body.token, centre_ids=[body.centre_id], action=CHECK_IN_ACTION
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
        raise _plain_error(
            status.HTTP_409_CONFLICT,
            CHECK_IN_ACTION,
            "SIMS could not save the check-in",
            "Wait a few seconds, then try again. "
            "If it keeps failing, ask your administrator for help.",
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
        raise _busy(CHECK_IN_ACTION) from exc


@router.post(
    "/check-out",
    response_model=AttendanceRecord,
    responses={
        400: {"model": QrCredentialErrorResponse},
        403: {"model": QrCredentialErrorResponse},
        404: {"model": QrCredentialErrorResponse},
        410: {"model": QrCredentialErrorResponse},
        409: {"model": QrCredentialErrorResponse},
        422: {"model": QrCredentialErrorResponse},
        429: {"model": QrCredentialErrorResponse},
    },
    dependencies=[Depends(require_permission("attendance.qr"))],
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
    _require_centre_and_lookup(db, access, body.centre_id, CHECK_OUT_ACTION)
    credential: QrCredential | None = None
    try:
        with _qr_checkout_rejection_handler(
            db,
            credential_id=lambda: credential.id if credential else None,
            centre_id=body.centre_id,
            actor_id=current_user.id,
            token=body.token,
        ):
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
        raise _too_many_scans(CHECK_OUT_ACTION) from exc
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
        raise _unknown_code_error(
            db, token=body.token, centre_ids=[body.centre_id], action=CHECK_OUT_ACTION
        )

    with _qr_checkout_rejection_handler(
        db,
        credential_id=lambda: credential.id,
        centre_id=body.centre_id,
        actor_id=current_user.id,
        token=body.token,
    ):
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
            if "attendance.qr" not in access.permissions_for(row.centre_id):
                raise _plain_error(
                    status.HTTP_403_FORBIDDEN,
                    CHECK_OUT_ACTION,
                    "your role does not allow QR check-in at this centre",
                    "Ask your administrator for access, then try again.",
                )
            centre_tz = centre_timezone(db, row.centre_id)
            now_local, now_utc, _ = _event_values(datetime.now(centre_tz), centre_tz)
    if row is None:
        _reject_qr_checkout(
            db,
            credential_id=credential.id,
            centre_id=body.centre_id,
            actor_id=current_user.id,
            token=body.token,
            reason="check_out_rejected",
            detail=NO_OPEN_CHECK_IN,
        )

    with _qr_checkout_rejection_handler(
        db,
        credential_id=lambda: credential.id,
        centre_id=body.centre_id,
        actor_id=current_user.id,
        token=body.token,
    ):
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
    if update_result.rowcount != 1:
        _reject_qr_checkout(
            db,
            credential_id=credential.id,
            centre_id=body.centre_id,
            actor_id=current_user.id,
            token=body.token,
            reason="check_out_rejected",
            detail=NO_OPEN_CHECK_IN,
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
    return _attendance_record(
        db, row.id, show_details=sevadar_details_visible(db, access, credential.sevadar_id)
    )
