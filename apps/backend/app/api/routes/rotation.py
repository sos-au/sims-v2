"""Rotation endpoints.

POST /rotation/cycles                                  — create a rotation cycle
GET  /rotation/cycles                                  — list cycles (with summary counts)
GET  /rotation/cycles/{cycle_id}                       — get a single cycle + summary
POST /rotation/cycles/{cycle_id}/generate-proposals    — auto-create KEEP proposals
GET  /rotation/cycles/{cycle_id}/proposals             — enriched proposal board view
PUT  /rotation/proposals/{proposal_id}                 — update a proposal (draft)
DELETE /rotation/proposals/{proposal_id}               — remove a from-waitlist proposal
POST /rotation/proposals/{proposal_id}/finalise        — toggle DRAFT/CONFIRMED
POST /rotation/cycles/{cycle_id}/finalise-all          — bulk-finalise every DRAFT proposal
GET  /rotation/cycles/{cycle_id}/final-rotations       — download final-rotations xlsx
GET  /rotation/cycles/{cycle_id}/final-rotations/zip   — combined + all areas, zipped as one file
POST /rotation/proposals/{proposal_id}/feedback        — upsert lead feedback
POST /rotation/cycles/{cycle_id}/confirm               — confirm cycle
"""

from __future__ import annotations

import io
import zipfile
from datetime import date
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import StreamingResponse
from pydantic import Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlmodel import SQLModel, select

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    allowed_centre_ids,
    allowed_centre_ids_for_permission,
    assert_centre_access,
    require_permission,
    require_privileged_permission,
)
from app.core.time import utc_now
from app.models.rotation import (
    OPEN_CYCLE_STATUSES,
    CycleStatus,
    LeadFeedbackCreate,
    ProposalAction,
    ProposalStatus,
    RotationCycle,
    RotationLeadFeedback,
    RotationProposal,
    RotationProposalBoardRead,
    RotationProposalCreate,
    RotationProposalRead,
    RotationProposalUpdate,
)
from app.models.sangat import Sangat, SangatStatus
from app.models.seva import SevaRole
from app.models.seva_area import (
    REGULAR_SEVA_EVENT_TYPE_CODE,
    EventType,
    SevaArea,
)
from app.services import audit_service
from app.services.catalogue_scope import resolve_catalogue_centre
from app.services.display_time import database_today
from app.services.feedback_sheet import build_feedback_workbook, parse_feedback_workbook
from app.services.final_rotation_sheet import (
    _items_for_area,
    build_final_rotation_workbook,
    build_single_area_workbook,
)
from app.services.rotation_service import (
    build_cycle_summary,
    build_proposal_board_item,
    generate_proposals_for_cycle,
    get_cycle_or_404,
)

router = APIRouter(prefix="/rotation", tags=["rotation"])


def _assert_export_access(access: CurrentAccess, centre_id: str) -> None:
    allowed_centre_ids_for_permission(access, "rotation.export", centre_id)


def _record_rotation_export(
    db: SessionDep,
    *,
    cycle_id: str,
    centre_id: str,
    actor_id: str,
    filter_scope: dict[str, Any],
    result: str,
) -> None:
    audit_service.record_audit(
        db,
        entity_type="rotation_export",
        entity_id=cycle_id,
        action="rotation.export",
        actor_id=actor_id,
        centre_id=centre_id,
        field="export",
        old_value=filter_scope,
        new_value=result,
    )
    db.commit()


# ---------------------------------------------------------------------------
# Request/Response schemas
# ---------------------------------------------------------------------------


class CycleCreateRequest(SQLModel):
    """Like RotationCycleCreate but with optional name (auto-generated if absent)."""

    centre_id: str
    category_area_id: str
    cycle_year: int = Field(ge=2000, le=2100)
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    opens_at: Optional[date] = None
    target_close_at: Optional[date] = None
    notes: Optional[str] = None


class CycleSummary(SQLModel):
    id: str
    centre_id: str
    category_area_id: str
    name: str
    cycle_year: int
    status: str
    opens_at: Optional[date] = None
    target_close_at: Optional[date] = None
    confirmed_at: Optional[date] = None
    notes: Optional[str] = None
    total_proposals: int = 0
    confirmed_proposals: int = 0
    by_action: dict[str, int] = {}


class GenerateProposalsResponse(SQLModel):
    created: int
    message: str


class FinaliseAllResponse(SQLModel):
    finalised: int
    message: str


class CategoryOption(SQLModel):
    id: str
    name: str
    code: str


class WaitlistIntakeRequest(SQLModel):
    """Bring waitlist sangat people into a cycle as NEW proposals. Provide explicit
    ``waitlist_entry_ids`` to hand-pick, or ``count`` to take the top N by queue
    position. If both are given, the explicit ids win. ``proposed_seva_area_id``
    and ``proposed_role`` optionally stamp every created proposal up front, so the
    planner doesn't have to set them one-by-one on the board afterwards."""

    count: Optional[int] = None
    waitlist_entry_ids: Optional[list[str]] = None
    proposed_seva_area_id: Optional[str] = None
    proposed_role: Optional[SevaRole] = None


# ---------------------------------------------------------------------------
# Centre scoping helper
# ---------------------------------------------------------------------------


def _proposal_centre_id(db, proposal: RotationProposal) -> str | None:
    """The centre that owns a proposal (via its rotation cycle)."""
    cycle = db.get(RotationCycle, proposal.rotation_cycle_id)
    return cycle.centre_id if cycle else None


def _assert_area_in_cycle(db: SessionDep, *, area_id: str, cycle: RotationCycle) -> None:
    area = db.get(SevaArea, area_id)
    if area is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Seva area not found")
    if area.depth != 2:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Seva area must be a depth-2 leaf.",
        )
    if area.parent_centre_id != resolve_catalogue_centre(db, cycle.centre_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Seva area belongs to a different centre catalogue.",
        )
    visited: set[str] = set()
    current = area
    while current is not None:
        if current.id in visited:
            break
        visited.add(current.id)
        if current.id == cycle.category_area_id:
            return
        current = db.get(SevaArea, current.parent_id) if current.parent_id else None
        if len(visited) > 20:
            break
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="Seva area must belong to the rotation cycle category.",
    )


def _validate_proposal_areas(db: SessionDep, *, cycle: RotationCycle, body) -> None:
    for area_id in (body.current_seva_area_id, body.proposed_seva_area_id):
        if area_id is not None:
            _assert_area_in_cycle(db, area_id=area_id, cycle=cycle)


# ---------------------------------------------------------------------------
# Cycles
# ---------------------------------------------------------------------------


@router.get(
    "/categories",
    response_model=list[CategoryOption],
    dependencies=[Depends(require_permission("rotation.read"))],
)
def list_categories(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    centre_id: str | None = Query(default=None),
) -> list[CategoryOption]:
    del current_user
    if centre_id is not None:
        allowed_centre_ids_for_permission(access, "rotation.read", centre_id)
        owners = {resolve_catalogue_centre(db, centre_id)}
    elif access.is_national:
        owners = None
    else:
        allowed = allowed_centre_ids_for_permission(access, "rotation.read")
        owners = {resolve_catalogue_centre(db, item) for item in allowed or []}
    stmt = (
        select(SevaArea)
        .join(EventType, SevaArea.event_type_id == EventType.id)
        .where(
            SevaArea.depth == 0,
            EventType.code == REGULAR_SEVA_EVENT_TYPE_CODE,
        )
    )
    if owners is not None:
        if not owners:
            return []
        stmt = stmt.where(SevaArea.parent_centre_id.in_(owners))
    areas = db.exec(stmt.order_by(SevaArea.name, SevaArea.id)).all()
    return [CategoryOption(id=a.id, name=a.name, code=a.code) for a in areas if a.is_active]


def _open_cycle_for_key(db, *, centre_id: str, category_area_id: str, cycle_year: int):
    return db.exec(
        select(RotationCycle).where(
            RotationCycle.centre_id == centre_id,
            RotationCycle.category_area_id == category_area_id,
            RotationCycle.cycle_year == cycle_year,
            RotationCycle.status.in_(OPEN_CYCLE_STATUSES),
        )
    ).first()


def _cycle_conflict(cycle: RotationCycle) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=(
            f"Rotation cycle '{cycle.name}' is still {cycle.status.value} for this "
            "centre/category/year. Confirm it before starting another."
        ),
    )


@router.post(
    "/cycles",
    response_model=CycleSummary,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("rotation.write"))],
)
def create_cycle(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, body: CycleCreateRequest
) -> CycleSummary:
    """Create a new RotationCycle.  auto-generates `name` if absent."""
    assert_centre_access(access, body.centre_id)
    cat_area = db.get(SevaArea, body.category_area_id)
    if cat_area is None or cat_area.depth != 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="category_area_id must reference a depth-0 (category) seva_area.",
        )
    if cat_area.parent_centre_id != resolve_catalogue_centre(db, body.centre_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="category_area_id belongs to a different centre catalogue.",
        )
    if not cat_area.is_active:
        raise HTTPException(status_code=422, detail="Category is inactive")

    # Auto-generate name
    from app.models.centre import Centre

    centre = db.get(Centre, body.centre_id)
    if centre is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Centre not found")

    existing = _open_cycle_for_key(
        db,
        centre_id=body.centre_id,
        category_area_id=body.category_area_id,
        cycle_year=body.cycle_year,
    )
    if existing is not None:
        raise _cycle_conflict(existing)

    name = body.name or f"{centre.name} {cat_area.name} {body.cycle_year} Rotation"

    cycle = RotationCycle(
        centre_id=body.centre_id,
        category_area_id=body.category_area_id,
        name=name,
        cycle_year=body.cycle_year,
        opens_at=body.opens_at,
        target_close_at=body.target_close_at,
        notes=body.notes,
        status=CycleStatus.DRAFT,
        created_by=current_user.id,
        updated_by=current_user.id,
    )
    db.add(cycle)
    try:
        db.flush()
    except IntegrityError as exc:
        # The pre-check is only advisory; the database index arbitrates races.
        db.rollback()
        existing = _open_cycle_for_key(
            db,
            centre_id=body.centre_id,
            category_area_id=body.category_area_id,
            cycle_year=body.cycle_year,
        )
        if existing is not None:
            raise _cycle_conflict(existing) from exc
        raise
    audit_service.record_registered(
        db,
        action="rotation.cycle_create",
        entity_type="rotation_cycle",
        entity_id=cycle.id,
        actor_id=current_user.id,
        centre_id=cycle.centre_id,
        field="status",
        old_value=None,
        new_value=cycle.status,
    )
    db.commit()
    db.refresh(cycle)

    summary = build_cycle_summary(db, cycle)
    return CycleSummary(
        id=cycle.id,
        centre_id=cycle.centre_id,
        category_area_id=cycle.category_area_id,
        name=cycle.name,
        cycle_year=cycle.cycle_year,
        status=cycle.status.value,
        opens_at=cycle.opens_at,
        target_close_at=cycle.target_close_at,
        confirmed_at=cycle.confirmed_at,
        notes=cycle.notes,
        **summary,
    )


@router.get(
    "/cycles",
    response_model=list[CycleSummary],
    dependencies=[Depends(require_permission("rotation.read"))],
)
def list_cycles(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    centre_id: str | None = Query(default=None),
    cycle_year: int | None = Query(default=None),
) -> list[CycleSummary]:
    stmt = select(RotationCycle)
    scoped_ids = allowed_centre_ids(access, centre_id)
    if scoped_ids is not None:
        if not scoped_ids:
            return []
        stmt = stmt.where(RotationCycle.centre_id.in_(scoped_ids))
    if cycle_year is not None:
        stmt = stmt.where(RotationCycle.cycle_year == cycle_year)

    cycles = db.exec(stmt.order_by(RotationCycle.cycle_year.desc(), RotationCycle.name)).all()
    result = []
    for cycle in cycles:
        summary = build_cycle_summary(db, cycle)
        result.append(
            CycleSummary(
                id=cycle.id,
                centre_id=cycle.centre_id,
                category_area_id=cycle.category_area_id,
                name=cycle.name,
                cycle_year=cycle.cycle_year,
                status=cycle.status.value,
                opens_at=cycle.opens_at,
                target_close_at=cycle.target_close_at,
                confirmed_at=cycle.confirmed_at,
                notes=cycle.notes,
                **summary,
            )
        )
    return result


@router.get(
    "/cycles/{cycle_id}",
    response_model=CycleSummary,
    dependencies=[Depends(require_permission("rotation.read"))],
)
def get_cycle(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, cycle_id: str
) -> CycleSummary:
    cycle = get_cycle_or_404(db, cycle_id)
    assert_centre_access(access, cycle.centre_id)
    summary = build_cycle_summary(db, cycle)
    return CycleSummary(
        id=cycle.id,
        centre_id=cycle.centre_id,
        category_area_id=cycle.category_area_id,
        name=cycle.name,
        cycle_year=cycle.cycle_year,
        status=cycle.status.value,
        opens_at=cycle.opens_at,
        target_close_at=cycle.target_close_at,
        confirmed_at=cycle.confirmed_at,
        notes=cycle.notes,
        **summary,
    )


@router.post(
    "/cycles/{cycle_id}/generate-proposals",
    response_model=GenerateProposalsResponse,
    dependencies=[Depends(require_permission("rotation.write"))],
)
def generate_proposals(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, cycle_id: str
) -> GenerateProposalsResponse:
    """Auto-create KEEP proposals for every active sevadar in this cycle's centre+category
    who does not already have a proposal in this cycle."""
    cycle = get_cycle_or_404(db, cycle_id)
    assert_centre_access(access, cycle.centre_id)
    created = generate_proposals_for_cycle(db, cycle, created_by=current_user.id)
    return GenerateProposalsResponse(
        created=created,
        message=f"Created {created} new proposals.",
    )


# ---------------------------------------------------------------------------
# Proposals
# ---------------------------------------------------------------------------


@router.get(
    "/cycles/{cycle_id}/proposals",
    response_model=list[RotationProposalBoardRead],
    dependencies=[Depends(require_permission("rotation.read"))],
)
def list_proposals(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    cycle_id: str,
    action: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    """Return enriched proposals for the board view."""
    cycle = get_cycle_or_404(db, cycle_id)
    assert_centre_access(access, cycle.centre_id)

    stmt = select(RotationProposal).where(RotationProposal.rotation_cycle_id == cycle_id)
    if action is not None:
        stmt = stmt.where(RotationProposal.action == action)

    proposals = db.exec(stmt).all()
    return [build_proposal_board_item(db, p) for p in proposals]


@router.post(
    "/cycles/{cycle_id}/proposals",
    response_model=RotationProposalRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("rotation.write"))],
)
def add_proposal(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    cycle_id: str,
    body: RotationProposalCreate,
) -> RotationProposalRead:
    """Manually add a single proposal to a cycle."""
    cycle = get_cycle_or_404(db, cycle_id)
    assert_centre_access(access, cycle.centre_id)
    _validate_proposal_areas(db, cycle=cycle, body=body)

    sangat = db.execute(
        text("SELECT centre_id FROM sangat WHERE id = :sangat_id AND status = 'ACTIVE'"),
        {"sangat_id": body.sangat_id},
    ).first()
    if sangat is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sangat person not found")
    assert_centre_access(access, sangat[0])
    if sangat[0] != cycle.centre_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Rotation cycle and sangat person must belong to the same centre.",
        )

    from app.models.waitlist import WaitlistEntry

    if body.from_waitlist:
        if body.waitlist_entry_id is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="waitlist_entry_id is required for a waitlist proposal.",
            )
        entry = db.get(WaitlistEntry, body.waitlist_entry_id)
        if entry is None or entry.deleted_at is not None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Waitlist entry not found"
            )
        assert_centre_access(access, entry.centre_id)
        if entry.centre_id != cycle.centre_id or entry.sangat_id != body.sangat_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Waitlist entry and proposal must belong to the same centre and sangat person."
                ),
            )
    elif body.waitlist_entry_id is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="waitlist_entry_id requires from_waitlist=true.",
        )

    existing = db.exec(
        select(RotationProposal).where(
            RotationProposal.rotation_cycle_id == cycle_id,
            RotationProposal.sangat_id == body.sangat_id,
        )
    ).first()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A proposal already exists for this sangat person in this cycle.",
        )

    proposal = RotationProposal(
        rotation_cycle_id=cycle_id,
        **body.model_dump(),
        created_by=current_user.id,
        updated_by=current_user.id,
    )
    db.add(proposal)
    db.flush()
    audit_service.record_registered(
        db,
        action="rotation.proposal_add",
        entity_type="rotation_proposal",
        entity_id=proposal.id,
        actor_id=current_user.id,
        centre_id=cycle.centre_id,
        field="sangat_id",
        old_value=None,
        new_value=proposal.sangat_id,
    )
    db.commit()
    db.refresh(proposal)
    return RotationProposalRead.model_validate(proposal, from_attributes=True)


@router.post(
    "/cycles/{cycle_id}/intake-waitlist",
    response_model=GenerateProposalsResponse,
    dependencies=[Depends(require_permission("rotation.write"))],
)
def intake_waitlist(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    cycle_id: str,
    body: WaitlistIntakeRequest,
) -> GenerateProposalsResponse:
    """Bring waitlist sangat people into cycle as NEW proposals — hand-picked
    (waitlist_entry_ids) or the top N by queue position (count)."""
    cycle = get_cycle_or_404(db, cycle_id)
    assert_centre_access(access, cycle.centre_id)
    if body.proposed_seva_area_id is not None:
        _assert_area_in_cycle(db, area_id=body.proposed_seva_area_id, cycle=cycle)

    from app.models.waitlist import WaitlistEntry, WaitlistStatus

    stmt = (
        select(WaitlistEntry)
        .join(Sangat, Sangat.id == WaitlistEntry.sangat_id)
        .where(
            WaitlistEntry.deleted_at.is_(None),
            WaitlistEntry.centre_id == cycle.centre_id,
            Sangat.centre_id == cycle.centre_id,
            Sangat.status == SangatStatus.ACTIVE,
        )
    )
    if body.waitlist_entry_ids:
        if len(body.waitlist_entry_ids) > 200:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="At most 200 waitlist entries may be selected.",
            )
        requested_ids = list(dict.fromkeys(body.waitlist_entry_ids))
        requested = db.exec(select(WaitlistEntry).where(WaitlistEntry.id.in_(requested_ids))).all()
        if len(requested) != len(set(requested_ids)):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Waitlist entry not found"
            )
        for entry in requested:
            if entry.centre_id != cycle.centre_id:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Waitlist entry and rotation cycle must belong to the same centre.",
                )
            sangat = db.get(Sangat, entry.sangat_id)
            if sangat is None or sangat.centre_id != cycle.centre_id:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Waitlist entry and sangat person must belong to the same centre.",
                )
        entries = db.exec(stmt.where(WaitlistEntry.id.in_(requested_ids))).all()
    else:
        entries = db.exec(
            stmt.where(WaitlistEntry.status == WaitlistStatus.WAITING).order_by(
                WaitlistEntry.position
            )
        ).all()
        if body.count is not None:
            entries = entries[: max(0, body.count)]

    existing_sangats = {
        p.sangat_id
        for p in db.exec(
            select(RotationProposal).where(RotationProposal.rotation_cycle_id == cycle_id)
        ).all()
    }
    created = 0
    for e in entries:
        if e.sangat_id in existing_sangats:
            continue
        db.add(
            RotationProposal(
                rotation_cycle_id=cycle_id,
                sangat_id=e.sangat_id,
                from_waitlist=True,
                waitlist_entry_id=e.id,
                action=ProposalAction.NEW,
                proposed_seva_area_id=body.proposed_seva_area_id,
                proposed_role=body.proposed_role,
                status=ProposalStatus.DRAFT,
                created_by=current_user.id,
                updated_by=current_user.id,
            )
        )
        existing_sangats.add(e.sangat_id)
        created += 1
    if created:
        audit_service.record_registered(
            db,
            action="rotation.intake_waitlist",
            entity_type="rotation_cycle",
            entity_id=cycle.id,
            actor_id=current_user.id,
            centre_id=cycle.centre_id,
            field="proposals_created",
            old_value=None,
            new_value=created,
        )
    db.commit()
    return GenerateProposalsResponse(
        created=created,
        message=f"Brought {created} waitlist sangat person(s) into the rotation.",
    )


@router.put(
    "/proposals/{proposal_id}",
    response_model=RotationProposalRead,
    dependencies=[Depends(require_permission("rotation.write"))],
)
def update_proposal(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    proposal_id: str,
    body: RotationProposalUpdate,
) -> RotationProposalRead:
    proposal = db.get(RotationProposal, proposal_id)
    if proposal is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Proposal not found")
    proposal_centre_id = _proposal_centre_id(db, proposal)
    assert_centre_access(access, proposal_centre_id)

    updates = body.model_dump(exclude_unset=True)
    cycle = get_cycle_or_404(db, proposal.rotation_cycle_id)
    if updates.get("proposed_seva_area_id") is not None:
        _assert_area_in_cycle(db, area_id=updates["proposed_seva_area_id"], cycle=cycle)
    old_action = proposal.action
    audit_before = {
        "proposed_seva_area_id": proposal.proposed_seva_area_id,
        "proposed_role": proposal.proposed_role,
        "comments": proposal.comments,
        "discontinuation_reason": proposal.discontinuation_reason,
    }

    # If action = DISCONTINUE, clear proposed area
    if updates.get("action") == ProposalAction.DISCONTINUE:
        updates["proposed_seva_area_id"] = None

    for field, value in updates.items():
        setattr(proposal, field, value)

    proposal.updated_by = current_user.id
    db.add(proposal)

    if "action" in updates and proposal.action != old_action:
        audit_service.record_registered(
            db,
            action="rotation.proposal_action",
            entity_type="rotation_proposal",
            entity_id=proposal.id,
            actor_id=current_user.id,
            centre_id=proposal_centre_id,
            field="action",
            old_value=old_action,
            new_value=proposal.action,
        )

    audit_after = {
        "proposed_seva_area_id": proposal.proposed_seva_area_id,
        "proposed_role": proposal.proposed_role,
        "comments": proposal.comments,
        "discontinuation_reason": proposal.discontinuation_reason,
    }
    audit_service.record_field_changes(
        db,
        entity_type="rotation_proposal",
        entity_id=proposal.id,
        actor_id=current_user.id,
        centre_id=proposal_centre_id,
        before=audit_before,
        after=audit_after,
        action="rotation.proposal_update",
    )

    db.commit()
    db.refresh(proposal)
    return RotationProposalRead.model_validate(proposal, from_attributes=True)


@router.delete(
    "/proposals/{proposal_id}",
    dependencies=[Depends(require_permission("rotation.write"))],
)
def delete_proposal(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, proposal_id: str
) -> dict:
    """Remove a from-waitlist NEW proposal — for when the planner brought someone in
    by mistake, or decided against them before confirming. Hard delete (mirrors
    delete_cycle); the underlying waitlist entry is untouched, so they remain WAITING
    and can be reconsidered or brought in again later.

    Only proposals with ``from_waitlist=True`` can be removed this way — an existing
    sevadar's KEEP/ROTATE proposal represents someone already active, and should go
    through the DISCONTINUE action instead (which keeps a record + reason), not a
    silent delete.
    """
    proposal = db.get(RotationProposal, proposal_id)
    if proposal is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Proposal not found")
    assert_centre_access(access, _proposal_centre_id(db, proposal))
    if not proposal.from_waitlist:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Only from-waitlist proposals can be removed this way — use Discontinue instead."
            ),
        )
    proposal_centre_id = _proposal_centre_id(db, proposal)
    sangat_id = proposal.sangat_id
    db.execute(
        text("DELETE FROM rotation_lead_feedback WHERE rotation_proposal_id = :pid"),
        {"pid": proposal_id},
    )
    db.execute(text("DELETE FROM rotation_proposal WHERE id = :pid"), {"pid": proposal_id})
    audit_service.record_registered(
        db,
        action="rotation.proposal_delete",
        entity_type="rotation_proposal",
        entity_id=proposal_id,
        actor_id=current_user.id,
        centre_id=proposal_centre_id,
        field="sangat_id",
        old_value=sangat_id,
        new_value=None,
    )
    db.commit()
    return {"deleted": True}


@router.post(
    "/proposals/{proposal_id}/finalise",
    response_model=RotationProposalRead,
    dependencies=[Depends(require_permission("rotation.write"))],
)
def finalise_proposal(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    proposal_id: str,
) -> RotationProposalRead:
    """Toggle proposal status between DRAFT and CONFIRMED."""
    proposal = db.get(RotationProposal, proposal_id)
    if proposal is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Proposal not found")
    proposal_centre_id = _proposal_centre_id(db, proposal)
    assert_centre_access(access, proposal_centre_id)

    old_status = proposal.status
    if proposal.status == ProposalStatus.DRAFT:
        proposal.status = ProposalStatus.CONFIRMED
        proposal.confirmed_by = current_user.id
        proposal.confirmed_at = utc_now()
    else:
        proposal.status = ProposalStatus.DRAFT
        proposal.confirmed_by = None
        proposal.confirmed_at = None

    proposal.updated_by = current_user.id
    db.add(proposal)

    audit_service.record_registered(
        db,
        action="rotation.proposal_status",
        entity_type="rotation_proposal",
        entity_id=proposal.id,
        actor_id=current_user.id,
        centre_id=proposal_centre_id,
        field="status",
        old_value=old_status,
        new_value=proposal.status,
    )

    db.commit()
    db.refresh(proposal)
    return RotationProposalRead.model_validate(proposal, from_attributes=True)


@router.post(
    "/cycles/{cycle_id}/finalise-all",
    response_model=FinaliseAllResponse,
    dependencies=[Depends(require_permission("rotation.write"))],
)
def finalise_all_proposals(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, cycle_id: str
) -> FinaliseAllResponse:
    """Bulk-finalise every DRAFT proposal in the cycle to CONFIRMED, so a
    coordinator doesn't have to click each row's checkmark individually
    before confirming the cycle."""
    cycle = get_cycle_or_404(db, cycle_id)
    assert_centre_access(access, cycle.centre_id)

    drafts = db.exec(
        select(RotationProposal).where(
            RotationProposal.rotation_cycle_id == cycle_id,
            RotationProposal.status == ProposalStatus.DRAFT,
        )
    ).all()

    now = utc_now()
    for proposal in drafts:
        proposal.status = ProposalStatus.CONFIRMED
        proposal.confirmed_by = current_user.id
        proposal.confirmed_at = now
        proposal.updated_by = current_user.id
        db.add(proposal)
        audit_service.record_registered(
            db,
            action="rotation.proposal_status",
            entity_type="rotation_proposal",
            entity_id=proposal.id,
            actor_id=current_user.id,
            centre_id=cycle.centre_id,
            field="status",
            old_value=ProposalStatus.DRAFT,
            new_value=ProposalStatus.CONFIRMED,
        )
    if drafts:
        audit_service.record_registered(
            db,
            action="rotation.finalise_all",
            entity_type="rotation_cycle",
            entity_id=cycle.id,
            actor_id=current_user.id,
            centre_id=cycle.centre_id,
            field="finalised_count",
            old_value=None,
            new_value=len(drafts),
        )
        audit_service.record_registered(
            db,
            action="rotation.proposal_bulk_status",
            entity_type="rotation_cycle",
            entity_id=cycle.id,
            actor_id=current_user.id,
            centre_id=cycle.centre_id,
            field="proposal_status",
            old_value="DRAFT",
            new_value=f"CONFIRMED count:{len(drafts)}",
        )
    db.commit()

    return FinaliseAllResponse(
        finalised=len(drafts),
        message=f"Finalised {len(drafts)} proposal(s).",
    )


@router.post(
    "/proposals/{proposal_id}/feedback",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("rotation.write"))],
)
def submit_feedback(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    proposal_id: str,
    body: LeadFeedbackCreate,
) -> dict:
    """Upsert lead feedback for a proposal from the current user."""
    proposal = db.get(RotationProposal, proposal_id)
    if proposal is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Proposal not found")
    assert_centre_access(access, _proposal_centre_id(db, proposal))
    cycle = get_cycle_or_404(db, proposal.rotation_cycle_id)
    if body.sangat_id != proposal.sangat_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Feedback sangat person must match the rotation proposal.",
        )
    _assert_area_in_cycle(db, area_id=body.seva_area_id, cycle=cycle)

    # Upsert: find existing feedback from this lead
    existing = db.exec(
        select(RotationLeadFeedback).where(
            RotationLeadFeedback.rotation_proposal_id == proposal_id,
            RotationLeadFeedback.lead_id == current_user.id,
        )
    ).first()

    if existing is not None:
        for field, value in body.model_dump().items():
            setattr(existing, field, value)
        existing.updated_by = current_user.id
        feedback = existing
    else:
        feedback = RotationLeadFeedback(
            rotation_proposal_id=proposal_id,
            lead_id=current_user.id,
            **body.model_dump(),
            created_by=current_user.id,
            updated_by=current_user.id,
        )
        db.add(feedback)

    db.flush()
    audit_service.record_registered(
        db,
        action="rotation.feedback_submit",
        entity_type="rotation_proposal",
        entity_id=proposal_id,
        actor_id=current_user.id,
        centre_id=_proposal_centre_id(db, proposal),
        field="feedback_id",
        old_value=None,
        new_value=feedback.id,
    )
    db.commit()
    db.refresh(feedback)
    return {"id": feedback.id, "rotation_proposal_id": feedback.rotation_proposal_id}


@router.get(
    "/cycles/{cycle_id}/feedback-form",
    dependencies=[Depends(require_privileged_permission("rotation.export"))],
)
def download_feedback_form(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    cycle_id: str,
    seva_area_id: str | None = Query(default=None),
) -> StreamingResponse:
    """Download a blank lead-feedback xlsx (optionally for one seva area),
    pre-filled with each sevadar's name + ID for the lead to rate."""
    cycle = db.get(RotationCycle, cycle_id)
    if cycle is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cycle not found")
    _assert_export_access(access, cycle.centre_id)
    if seva_area_id:
        _assert_area_in_cycle(db, area_id=seva_area_id, cycle=cycle)

    area_name = cycle.name
    if seva_area_id:
        a = db.execute(
            text("SELECT name FROM seva_area WHERE id = :id"), {"id": seva_area_id}
        ).first()
        if a:
            area_name = a[0]

    q = (
        "SELECT sd.id sevadar_id, sd.simsv1_sevadar_id, sd.card_id, "
        "alias.external_id human_ref, "
        "m.title title, m.first_name fn, m.last_name ln "
        "FROM rotation_proposal p "
        "JOIN sangat m ON m.id = p.sangat_id "
        "AND m.status = 'ACTIVE' "
        "JOIN sevadar sd ON sd.sangat_id = p.sangat_id "
        "AND sd.status = 'Active' "
        "LEFT JOIN external_identifier_alias alias ON alias.entity_type = 'sevadar' "
        "AND alias.entity_uuid = sd.id AND alias.identifier_type = 'HUMAN_REF' "
        "AND alias.valid_from <= CURRENT_TIMESTAMP "
        "AND (alias.valid_to IS NULL OR alias.valid_to > CURRENT_TIMESTAMP) "
        "WHERE p.rotation_cycle_id = :cid"
    )
    params: dict = {"cid": cycle_id}
    if seva_area_id:
        q += " AND p.current_seva_area_id = :area"
        params["area"] = seva_area_id
    q += " ORDER BY m.first_name, m.last_name, p.id"
    rows = [
        {
            "title": r.title,
            "first_name": r.fn,
            "last_name": r.ln,
            "sevadar_id": r.human_ref
            or (f"#{r.simsv1_sevadar_id}" if r.simsv1_sevadar_id is not None else "Unavailable"),
        }
        for r in db.execute(text(q), params).all()
    ]

    buf = build_feedback_workbook(rows, area_name)
    _record_rotation_export(
        db,
        cycle_id=cycle_id,
        centre_id=cycle.centre_id,
        actor_id=current_user.id,
        filter_scope={"seva_area_id": seva_area_id},
        result=f"rows:{len(rows)}",
    )
    safe = "".join(c if c.isalnum() else "_" for c in area_name)[:40] or "feedback"
    fname = f"feedback_{safe}_{cycle.cycle_year}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


def _final_rotation_items(db: SessionDep, cycle_id: str) -> list[dict]:
    """Enriched board items for every KEEP/ROTATE/NEW/DISCONTINUE proposal in a
    cycle — the shared input to every final-rotations xlsx builder."""
    proposals = db.exec(
        select(RotationProposal).where(RotationProposal.rotation_cycle_id == cycle_id)
    ).all()

    sangat_ids = [p.sangat_id for p in proposals]
    sangat_rows: dict[str, dict] = {}
    if sangat_ids:
        placeholders = ", ".join(f":s{i}" for i in range(len(sangat_ids)))
        rows = db.execute(
            text(
                f"SELECT s.id, s.title, s.mobile, sd.email "
                f"FROM sangat s LEFT JOIN sevadar sd ON sd.sangat_id = s.id "
                f"WHERE s.id IN ({placeholders})"
            ),
            {f"s{i}": sid for i, sid in enumerate(sangat_ids)},
        ).all()
        sangat_rows = {str(r[0]): {"title": r[1], "mobile": r[2], "email": r[3]} for r in rows}

    items = []
    for p in proposals:
        if p.action.value not in ("KEEP", "ROTATE", "NEW", "DISCONTINUE"):
            continue
        item = build_proposal_board_item(db, p)
        item.update(sangat_rows.get(p.sangat_id, {}))
        items.append(item)
    return items


@router.get(
    "/cycles/{cycle_id}/final-rotations",
    dependencies=[Depends(require_privileged_permission("rotation.export"))],
)
def download_final_rotations(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    cycle_id: str,
    area: str | None = Query(default=None),
) -> StreamingResponse:
    """Download the colour-coded "final rotations" workbook: Heads & 2ICs, one
    sheet per area, and a flat searchable master list. Pass ``area`` (the
    area's display name, e.g. "Cleaning") to instead get a single-sheet xlsx
    for just that one area — for sending straight to that area's coordinator."""
    cycle = get_cycle_or_404(db, cycle_id)
    _assert_export_access(access, cycle.centre_id)

    items = _final_rotation_items(db, cycle_id)

    if area:
        buf = build_single_area_workbook(cycle.name, area, items)
        safe = "".join(c if c.isalnum() else "_" for c in area)[:40] or "area"
        fname = f"final_rotation_{safe}_{cycle.cycle_year}.xlsx"
    else:
        buf = build_final_rotation_workbook(cycle.name, items)
        fname = f"final_rotations_{cycle.cycle_year}.xlsx"
    export_items = _items_for_area(area, items) if area else items
    _record_rotation_export(
        db,
        cycle_id=cycle_id,
        centre_id=cycle.centre_id,
        actor_id=current_user.id,
        filter_scope={"area": area},
        result=f"rows:{len(export_items)}",
    )
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get(
    "/cycles/{cycle_id}/final-rotations/zip",
    dependencies=[Depends(require_privileged_permission("rotation.export"))],
)
def download_final_rotations_zip(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    cycle_id: str,
    areas: list[str] = Query(default=[]),
) -> StreamingResponse:
    """The combined workbook plus a single-sheet xlsx for each of ``areas``,
    bundled into one zip — so "download everything" is one file, not N."""
    cycle = get_cycle_or_404(db, cycle_id)
    _assert_export_access(access, cycle.centre_id)

    items = _final_rotation_items(db, cycle_id)

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
        combined = build_final_rotation_workbook(cycle.name, items)
        zf.writestr(f"final_rotations_{cycle.cycle_year}.xlsx", combined.getvalue())
        for area in areas:
            buf = build_single_area_workbook(cycle.name, area, items)
            safe = "".join(c if c.isalnum() else "_" for c in area)[:40] or "area"
            zf.writestr(f"final_rotation_{safe}_{cycle.cycle_year}.xlsx", buf.getvalue())
    zip_buf.seek(0)

    _record_rotation_export(
        db,
        cycle_id=cycle_id,
        centre_id=cycle.centre_id,
        actor_id=current_user.id,
        filter_scope={"areas": areas},
        result=f"rows:{len(items)},files:{len(areas) + 1}",
    )

    fname = f"final_rotations_{cycle.cycle_year}.zip"
    return StreamingResponse(
        zip_buf,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


class FeedbackUploadResult(SQLModel):
    matched: int
    unmatched: int
    created: int
    updated: int
    unmatched_names: list[str] = []


def _feedback_roster_indexes(roster: list[Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    by_reference: dict[str, Any] = {}
    by_prefix: dict[str, Any] = {}
    ambiguous: set[str] = set()
    for row in roster:
        keys = [
            row.human_ref,
            f"#{row.simsv1_sevadar_id}" if row.simsv1_sevadar_id is not None else None,
            getattr(row, "card_id", None),
            str(row.mid)[:8],
        ]
        for key in keys:
            if not key:
                continue
            normalised = key.lower()
            if normalised in ambiguous:
                continue
            index = by_prefix if key == str(row.mid)[:8] else by_reference
            if normalised in index:
                index.pop(normalised, None)
                ambiguous.add(normalised)
            else:
                index[normalised] = row
    return by_reference, by_prefix


@router.post(
    "/cycles/{cycle_id}/feedback/upload",
    dependencies=[Depends(require_permission("rotation.write"))],
)
def upload_feedback(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    cycle_id: str,
    file: UploadFile = File(...),
) -> FeedbackUploadResult:
    """Import a filled lead-feedback sheet: match each row to a proposal (by the
    embedded Sevadar ID prefix, else First+Last) and upsert the lead's feedback."""
    cycle = db.get(RotationCycle, cycle_id)
    if cycle is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cycle not found")
    assert_centre_access(access, cycle.centre_id)

    try:
        parsed = parse_feedback_workbook(file.file.read())
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Could not read the spreadsheet — please upload a valid .xlsx feedback form.",
        )

    roster = db.execute(
        text(
            "SELECT p.id pid, p.sangat_id mid, p.current_seva_area_id area, "
            "alias.external_id human_ref, sd.simsv1_sevadar_id, sd.card_id, "
            "LOWER(TRIM(m.first_name)) fn, LOWER(TRIM(m.last_name)) ln "
            "FROM rotation_proposal p JOIN sangat m ON m.id = p.sangat_id "
            "AND m.status = 'ACTIVE' "
            "JOIN sevadar sd ON sd.sangat_id = p.sangat_id "
            "AND sd.status = 'Active' "
            "LEFT JOIN external_identifier_alias alias ON alias.entity_type = 'sevadar' "
            "AND alias.entity_uuid = sd.id AND alias.identifier_type = 'HUMAN_REF' "
            "AND alias.valid_from <= CURRENT_TIMESTAMP "
            "AND (alias.valid_to IS NULL OR alias.valid_to > CURRENT_TIMESTAMP) "
            "WHERE p.rotation_cycle_id = :cid "
            "ORDER BY m.first_name, m.last_name, p.id"
        ),
        {"cid": cycle_id},
    ).all()
    by_reference, by_prefix = _feedback_roster_indexes(roster)
    by_name: dict[tuple[str, str], Any] = {}
    duplicate_names: set[tuple[str, str]] = set()
    for roster_row in roster:
        name_key = ((roster_row.fn or ""), (roster_row.ln or ""))
        if name_key in by_name:
            duplicate_names.add(name_key)
            by_name.pop(name_key, None)
        elif name_key not in duplicate_names:
            by_name[name_key] = roster_row
    by_number = {str(index + 1): row for index, row in enumerate(roster)}

    matched = created = updated = 0
    unmatched_names: list[str] = []
    now = utc_now()

    for row in parsed:
        if not row["fields"]:
            continue  # nothing filled in for this sevadar
        row_number = (row.get("row_number") or "").strip()
        sid = (row.get("sid") or "").strip()
        if sid in {"—", "-", "Unavailable"}:
            sid = ""
        prop = by_reference.get(sid.lower()) if sid else None
        if prop is None and sid:
            prop = by_prefix.get(sid.lower())
        name_key = (
            (row.get("first") or "").strip().lower(),
            (row.get("last") or "").strip().lower(),
        )
        if prop is None and not sid and name_key not in duplicate_names:
            prop = by_name.get(name_key)
        if prop is None and not sid and row_number.isdigit():
            prop = by_number.get(row_number)
        if prop is None:
            label = " ".join(p for p in (row.get("first"), row.get("last")) if p)
            label = label or "Unmatched feedback row"
            unmatched_names.append(label)
            continue

        matched += 1
        existing = db.exec(
            select(RotationLeadFeedback).where(
                RotationLeadFeedback.rotation_proposal_id == prop.pid,
                RotationLeadFeedback.lead_id == current_user.id,
            )
        ).first()
        if existing is not None:
            for fld, val in row["fields"].items():
                setattr(existing, fld, val)
            existing.submitted_at = now
            existing.updated_by = current_user.id
            updated += 1
        else:
            db.add(
                RotationLeadFeedback(
                    rotation_proposal_id=prop.pid,
                    sangat_id=prop.mid,
                    lead_id=current_user.id,
                    seva_area_id=prop.area or cycle.category_area_id,
                    submitted_at=now,
                    created_by=current_user.id,
                    updated_by=current_user.id,
                    **row["fields"],
                )
            )
            created += 1

    audit_service.record_registered(
        db,
        action="rotation.feedback_upload",
        entity_type="rotation_cycle",
        entity_id=cycle_id,
        actor_id=current_user.id,
        centre_id=cycle.centre_id,
        field="matched",
        old_value=None,
        new_value=matched,
    )
    db.commit()
    return FeedbackUploadResult(
        matched=matched,
        unmatched=len(unmatched_names),
        created=created,
        updated=updated,
        unmatched_names=unmatched_names[:50],
    )


@router.delete(
    "/cycles/{cycle_id}",
    dependencies=[Depends(require_permission("rotation.write"))],
)
def delete_cycle(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, cycle_id: str
) -> dict:
    """Delete a rotation cycle and everything under it (proposals + lead feedback).

    Hard delete — this is for removing a mistaken or abandoned cycle. Deleting a
    CONFIRMED cycle is allowed but discards its record.
    """
    cycle = get_cycle_or_404(db, cycle_id)
    assert_centre_access(access, cycle.centre_id)
    centre_id = cycle.centre_id
    cycle_name = cycle.name
    # FK-safe order: lead_feedback -> proposals -> cycle.
    db.execute(
        text(
            "DELETE FROM rotation_lead_feedback "
            "WHERE rotation_proposal_id IN ("
            "SELECT id FROM rotation_proposal WHERE rotation_cycle_id = :cid"
            ")"
        ),
        {"cid": cycle_id},
    )
    db.execute(
        text("DELETE FROM rotation_proposal WHERE rotation_cycle_id = :cid"),
        {"cid": cycle_id},
    )
    db.execute(text("DELETE FROM rotation_cycle WHERE id = :cid"), {"cid": cycle_id})
    audit_service.record_registered(
        db,
        action="rotation.cycle_delete",
        entity_type="rotation_cycle",
        entity_id=cycle_id,
        actor_id=current_user.id,
        centre_id=centre_id,
        field="name",
        old_value=cycle_name,
        new_value=None,
    )
    db.commit()
    return {"deleted": True}


@router.post(
    "/cycles/{cycle_id}/start",
    response_model=CycleSummary,
    dependencies=[Depends(require_permission("rotation.write"))],
)
def start_cycle(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, cycle_id: str
) -> CycleSummary:
    """Open a DRAFT cycle for review (DRAFT -> IN_REVIEW). Requires at least one
    proposal; this locks in the roster as the active working/feedback board."""
    cycle = get_cycle_or_404(db, cycle_id)
    assert_centre_access(access, cycle.centre_id)
    if cycle.status != CycleStatus.DRAFT:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cycle is already {cycle.status.value}; only a DRAFT cycle can be started.",
        )
    has_proposal = db.exec(
        select(RotationProposal).where(RotationProposal.rotation_cycle_id == cycle_id)
    ).first()
    if has_proposal is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Generate proposals (and optionally bring in waitlist sangat people) "
                "before starting."
            ),
        )
    cycle.status = CycleStatus.IN_REVIEW
    cycle.opens_at = cycle.opens_at or database_today(db)
    cycle.updated_by = current_user.id
    db.add(cycle)
    audit_service.record_registered(
        db,
        action="rotation.cycle_start",
        entity_type="rotation_cycle",
        entity_id=cycle.id,
        actor_id=current_user.id,
        centre_id=cycle.centre_id,
        field="status",
        old_value=CycleStatus.DRAFT,
        new_value=CycleStatus.IN_REVIEW,
    )
    db.commit()
    db.refresh(cycle)
    summary = build_cycle_summary(db, cycle)
    return CycleSummary(
        id=cycle.id,
        centre_id=cycle.centre_id,
        category_area_id=cycle.category_area_id,
        name=cycle.name,
        cycle_year=cycle.cycle_year,
        status=cycle.status.value,
        opens_at=cycle.opens_at,
        target_close_at=cycle.target_close_at,
        confirmed_at=cycle.confirmed_at,
        notes=cycle.notes,
        **summary,
    )


@router.post(
    "/cycles/{cycle_id}/confirm",
    response_model=CycleSummary,
    dependencies=[Depends(require_permission("rotation.write"))],
)
def confirm_cycle(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, cycle_id: str
) -> CycleSummary:
    """Confirm a cycle.  All proposals must have status=CONFIRMED first.
    Returns HTTP 409 with a clear message if any proposals are still DRAFT.
    """
    cycle = get_cycle_or_404(db, cycle_id)
    assert_centre_access(access, cycle.centre_id)

    all_proposals = db.exec(
        select(RotationProposal).where(RotationProposal.rotation_cycle_id == cycle_id)
    ).all()

    if not all_proposals:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cycle has no proposals. Generate proposals before confirming.",
        )

    draft_count = sum(1 for p in all_proposals if p.status == ProposalStatus.DRAFT)
    if draft_count > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"{draft_count} proposal(s) are still DRAFT. "
                "Finalise all proposals before confirming the cycle."
            ),
        )

    cycle.status = CycleStatus.CONFIRMED
    cycle.confirmed_at = database_today(db)
    cycle.updated_by = current_user.id
    db.add(cycle)
    audit_service.record_registered(
        db,
        action="rotation.cycle_confirm",
        entity_type="rotation_cycle",
        entity_id=cycle.id,
        actor_id=current_user.id,
        centre_id=cycle.centre_id,
        field="status",
        old_value=None,
        new_value=CycleStatus.CONFIRMED,
    )
    db.commit()
    db.refresh(cycle)

    summary = build_cycle_summary(db, cycle)
    return CycleSummary(
        id=cycle.id,
        centre_id=cycle.centre_id,
        category_area_id=cycle.category_area_id,
        name=cycle.name,
        cycle_year=cycle.cycle_year,
        status=cycle.status.value,
        opens_at=cycle.opens_at,
        target_close_at=cycle.target_close_at,
        confirmed_at=cycle.confirmed_at,
        notes=cycle.notes,
        **summary,
    )
