"""Today's count: open headline numbers and a permission-gated breakdown (Decision 042)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlmodel import Session

from app.api.deps import CurrentAccess, SessionDep, assert_centre_permission, require_permission
from app.services import todays_count as service
from app.services.identifiers import DatabaseCentreNotConfigured, database_centre_id

router = APIRouter(prefix="/todays-count", tags=["todays-count"])

BREAKDOWN = "todays_count.breakdown"
SETUP_TEXT = (
    "Today's count is not available: this database's centre is not set. "
    "Ask the system administrator to set it."
)


class TodaysCountResponse(BaseModel):
    on_site_now: int
    checked_in_today: int
    as_of: datetime


class TodaysCountSlot(BaseModel):
    slot_start: datetime
    slot_end: datetime
    check_ins: int
    check_outs: int
    currently_on_site: int
    checked_in_so_far: int
    in_progress: bool
    # The zone short name (for example AEDT), only on a time that happens twice
    # today because the clocks went back.
    slot_start_zone: str | None
    slot_end_zone: str | None


class TodaysCountBreakdownResponse(TodaysCountResponse):
    slot_minutes: Literal[30, 60]
    slots: list[TodaysCountSlot]


def _centre_id(db: Session) -> str:
    try:
        return database_centre_id(db)
    except DatabaseCentreNotConfigured as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=SETUP_TEXT) from exc


# No user dependency on purpose: people on site read this with no sign-in,
# and a stale cookie must not turn it into a 401.
@router.get("", response_model=TodaysCountResponse)
def get_todays_count(*, db: SessionDep) -> TodaysCountResponse:
    counts = service.todays_counts(db, _centre_id(db))
    return TodaysCountResponse(
        on_site_now=counts.on_site_now,
        checked_in_today=counts.checked_in_today,
        as_of=counts.as_of,
    )


@router.get(
    "/breakdown",
    response_model=TodaysCountBreakdownResponse,
    dependencies=[Depends(require_permission(BREAKDOWN))],
)
def get_todays_count_breakdown(
    *,
    db: SessionDep,
    access: CurrentAccess,
    # Only 30 and 60 pass: at least 30, at most 60, in steps of 30.
    slot_minutes: Annotated[int, Query(ge=30, le=60, multiple_of=30)] = 30,
) -> TodaysCountBreakdownResponse:
    centre_id = _centre_id(db)
    assert_centre_permission(access, BREAKDOWN, centre_id)
    counts, slots = service.todays_breakdown(db, centre_id, slot_minutes=slot_minutes)
    return TodaysCountBreakdownResponse(
        on_site_now=counts.on_site_now,
        checked_in_today=counts.checked_in_today,
        as_of=counts.as_of,
        slot_minutes=30 if slot_minutes == 30 else 60,
        slots=[
            TodaysCountSlot(
                slot_start=s.slot_start,
                slot_end=s.slot_end,
                check_ins=s.check_ins,
                check_outs=s.check_outs,
                currently_on_site=s.currently_on_site,
                checked_in_so_far=s.checked_in_so_far,
                in_progress=s.in_progress,
                slot_start_zone=s.slot_start_zone,
                slot_end_zone=s.slot_end_zone,
            )
            for s in slots
        ],
    )
