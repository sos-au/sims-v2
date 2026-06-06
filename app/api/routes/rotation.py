"""Rotation endpoints.

POST /rotation/cycles                              — create a rotation cycle
GET  /rotation/cycles                              — list rotation cycles
GET  /rotation/cycles/{cycle_id}                   — get a single cycle
POST /rotation/cycles/{cycle_id}/proposals         — add proposals to a cycle
GET  /rotation/cycles/{cycle_id}/proposals         — list proposals for a cycle
PUT  /rotation/proposals/{proposal_id}             — update a proposal (draft)
POST /rotation/proposals/{proposal_id}/feedback    — submit lead feedback
POST /rotation/cycles/{cycle_id}/confirm           — confirm a cycle (marks all proposals CONFIRMED)
"""

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import CurrentUser, SessionDep
from app.models.rotation import (
    LeadFeedbackCreate,
    RotationCycleCreate,
    RotationCycleRead,
    RotationProposalCreate,
    RotationProposalRead,
    RotationProposalUpdate,
)

router = APIRouter(prefix="/rotation", tags=["rotation"])


@router.post("/cycles", response_model=RotationCycleRead, status_code=status.HTTP_201_CREATED)
def create_cycle(
    *, db: SessionDep, current_user: CurrentUser, body: RotationCycleCreate
) -> RotationCycleRead:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet")


@router.get("/cycles", response_model=list[RotationCycleRead])
def list_cycles(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    centre_id: str | None = Query(default=None),
    cycle_year: int | None = Query(default=None),
) -> list[RotationCycleRead]:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet")


@router.get("/cycles/{cycle_id}", response_model=RotationCycleRead)
def get_cycle(
    *, db: SessionDep, current_user: CurrentUser, cycle_id: str
) -> RotationCycleRead:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet")


@router.post(
    "/cycles/{cycle_id}/proposals",
    response_model=RotationProposalRead,
    status_code=status.HTTP_201_CREATED,
)
def add_proposal(
    *, db: SessionDep, current_user: CurrentUser, cycle_id: str, body: RotationProposalCreate
) -> RotationProposalRead:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet")


@router.get("/cycles/{cycle_id}/proposals", response_model=list[RotationProposalRead])
def list_proposals(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    cycle_id: str,
    action: str | None = Query(default=None),
) -> list[RotationProposalRead]:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet")


@router.put("/proposals/{proposal_id}", response_model=RotationProposalRead)
def update_proposal(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    proposal_id: str,
    body: RotationProposalUpdate,
) -> RotationProposalRead:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet")


@router.post(
    "/proposals/{proposal_id}/feedback",
    status_code=status.HTTP_201_CREATED,
)
def submit_feedback(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    proposal_id: str,
    body: LeadFeedbackCreate,
) -> dict:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet")


@router.post("/cycles/{cycle_id}/confirm", response_model=RotationCycleRead)
def confirm_cycle(
    *, db: SessionDep, current_user: CurrentUser, cycle_id: str
) -> RotationCycleRead:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Not implemented yet")
