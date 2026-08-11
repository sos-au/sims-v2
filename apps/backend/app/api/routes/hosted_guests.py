"""Hosted guest profile routes — cross-deployment guest seva/attendance."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    assert_centre_access,
    require_permission,
)
from app.models.hosted_guest import (
    HostedGuestImportRequest,
    HostedGuestListResponse,
    HostedGuestRecord,
)
from app.services import guest_handoff as guest_service

router = APIRouter(prefix="/hosted-guests", tags=["hosted-guests"])


@router.get(
    "",
    response_model=HostedGuestListResponse,
    dependencies=[Depends(require_permission("sevadar.read"))],
)
def list_hosted_guest_profiles(
    *,
    db: SessionDep,
    access: CurrentAccess,
    centre_id: str,
) -> HostedGuestListResponse:
    """List hosted guest profiles at an ops centre."""
    assert_centre_access(access, centre_id)
    return guest_service.list_hosted_guests(db, centre_id=centre_id)


@router.post(
    "/import",
    response_model=HostedGuestRecord,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("sevadar.write"))],
)
def import_hosted_guest_profile(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    body: HostedGuestImportRequest,
) -> HostedGuestRecord:
    """Import a guest handoff packet from another centre deployment.

    Each centre runs its own SIMS instance and database. The home centre exports
    a signed handoff when recording an operational placement; the ops centre
    imports it here to create a local hosted sevadar, QR credential, and link
    to the home identity via external alias.
    """
    from sqlmodel import select

    from app.models.centre import Centre

    ops_centre_id = body.ops_centre_id
    if ops_centre_id is None:
        centre = db.exec(
            select(Centre).where(
                Centre.code == body.packet.ops_centre_code,
                Centre.is_active == True,  # noqa: E712
            )
        ).first()
        if centre is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Centre code {body.packet.ops_centre_code!r} not found in this deployment",
            )
        ops_centre_id = centre.id
    assert_centre_access(access, ops_centre_id)
    body.ops_centre_id = ops_centre_id
    return guest_service.import_hosted_guest(db, body=body, actor_id=current_user.id)


@router.post(
    "/{profile_id}/end",
    response_model=HostedGuestRecord,
    dependencies=[Depends(require_permission("sevadar.write"))],
)
def end_hosted_guest_profile(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    profile_id: str,
) -> HostedGuestRecord:
    """End an active hosted guest visit at the ops centre."""
    from app.models.hosted_guest import HostedGuestProfile

    row = db.get(HostedGuestProfile, profile_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hosted guest not found")
    assert_centre_access(access, row.ops_centre_id)
    return guest_service.end_hosted_guest(db, profile_id=profile_id, actor_id=current_user.id)
