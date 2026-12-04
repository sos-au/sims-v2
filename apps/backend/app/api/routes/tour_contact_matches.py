"""Read-only imported-contact match preview and a separate explicit confirmation."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from app.api.deps import CurrentAccess, CurrentUser, SessionDep
from app.api.routes.tour_allocation import require_national_tour_planner
from app.models.tour_allocation import TourHost
from app.models.tour_contact_match import (
    TourContactMatchConfirm,
    TourContactMatchPreview,
    TourContactMatchResult,
)
from app.services import tour_contact_matches

router = APIRouter(
    prefix="/tour-eoi/allocation/{destination}/contacts/matches",
    tags=["tour-eoi"],
    dependencies=[Depends(require_national_tour_planner)],
)


@router.get("")
def preview_tour_contact_matches(
    destination: TourHost,
    location: Annotated[str, Query(min_length=1, max_length=64)],
    db: SessionDep,
    access: CurrentAccess,
    response: Response,
) -> TourContactMatchPreview:
    response.headers["Cache-Control"] = "no-store"
    return tour_contact_matches.preview(db, destination, location, access)


@router.post("/confirm")
def confirm_tour_contact_matches(
    destination: TourHost,
    body: TourContactMatchConfirm,
    db: SessionDep,
    access: CurrentAccess,
    user: CurrentUser,
) -> TourContactMatchResult:
    return tour_contact_matches.confirm(db, destination, body, access, user.id)
