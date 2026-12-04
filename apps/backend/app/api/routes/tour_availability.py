"""Protected round-trip planning workbooks; these routes never create or remove seva."""

from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile

from app.api.deps import (
    CurrentAccess,
    CurrentAuthSession,
    CurrentUser,
    SessionDep,
    require_totp_assurance,
)
from app.services import tour_allocation as plans
from app.services import tour_availability as sheets
from app.services.tour_allocation_candidates import Destination
from app.services.tour_availability_roster import get_roster
from app.services.tour_availability_workbook import MAX_UPLOAD_BYTES
from app.services.tour_eoi_settings import effective_settings

router = APIRouter()
_PRIVATE = {"Cache-Control": "private, no-store"}


def _event(db, destination, event_id, access, auth_session):
    event = plans.readable_event(db, destination, event_id, access)
    permission = "reports.allocation.export"
    if permission not in access.permissions_for(event.centre_id):
        raise HTTPException(403, "Allocation export permission is required for this tour.")
    require_totp_assurance(auth_session, permission=permission)
    return event


def _snapshot(db, destination, event, access, config):
    return sheets.snapshot(
        event.id, destination, get_roster(db, destination, event, config, access)
    )


def _file(file: UploadFile) -> bytes:
    if not (file.filename or "").lower().endswith(".xlsx"):
        raise HTTPException(
            422, "Unzip the download and upload one edited master or area .xlsx workbook."
        )
    payload = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(payload) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "The workbook exceeds the 2 MB upload limit.")
    return payload


@router.get(
    "/{destination}/{event_id}/spreadsheet",
    response_class=Response,
    responses={
        200: {"content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}}}
    },
)
def download_availability(
    destination: Destination,
    event_id: str,
    db: SessionDep,
    access: CurrentAccess,
    auth_session: CurrentAuthSession,
    user: CurrentUser,
) -> Response:
    event = _event(db, destination, event_id, access, auth_session)
    content = sheets.download(
        db, event, _snapshot(db, destination, event, access, effective_settings(db)), user.id
    )
    return Response(
        content,
        media_type="application/zip",
        headers={
            **_PRIVATE,
            "Content-Disposition": f'attachment; filename="{destination}-allocations.zip"',
        },
    )


@router.post("/{destination}/{event_id}/spreadsheet/preview")
def preview_availability(
    destination: Destination,
    event_id: str,
    db: SessionDep,
    access: CurrentAccess,
    auth_session: CurrentAuthSession,
    user: CurrentUser,
    response: Response,
    file: Annotated[UploadFile, File()],
) -> sheets.TourAvailabilityPreview:
    event = _event(db, destination, event_id, access, auth_session)
    response.headers.update(_PRIVATE)
    payload = _file(file)
    return sheets.review(
        _snapshot(db, destination, event, access, effective_settings(db)), payload, user.id
    ).preview


@router.post("/{destination}/{event_id}/spreadsheet/confirm")
def confirm_availability(
    destination: Destination,
    event_id: str,
    db: SessionDep,
    access: CurrentAccess,
    auth_session: CurrentAuthSession,
    user: CurrentUser,
    response: Response,
    file: Annotated[UploadFile, File()],
    preview_token: Annotated[str, Form(min_length=64, max_length=64)],
) -> sheets.TourAvailabilityResult:
    _event(db, destination, event_id, access, auth_session)
    response.headers.update(_PRIVATE)
    payload = _file(file)
    with plans.mutation(db, destination, event_id, access) as (event, config):
        current = _snapshot(db, destination, event, access, config)
        return sheets.confirm(db, event, current, payload, user.id, preview_token)
