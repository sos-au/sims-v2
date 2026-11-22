"""National Tour EOI planners' workspace; all writes are planning drafts."""

from collections import defaultdict
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.deps import CurrentAccess, CurrentUser, SessionDep
from app.api.routes import tour_eoi as eoi
from app.core.time import centre_today
from app.models.role_enum import Role
from app.models.tour_allocation import (
    TourAllocationBulkCreate,
    TourAllocationCandidate,
    TourAllocationCreate,
    TourAllocationUpdate,
    TourAllocationWorkspace,
)
from app.services import tour_allocation as plans
from app.services.tour_allocation_candidates import Destination


def require_tour_planner(access: CurrentAccess) -> None:
    if Role.NATIONAL_ADMIN.value not in access.role_names or not {
        "tour_eoi.read",
        "tour.manage",
    }.issubset(access.national_permissions):
        raise HTTPException(
            403, "Tour allocation requires a national administrator with tour permissions."
        )


router = APIRouter(
    prefix="/tour-eoi/allocation", tags=["tour-eoi"], dependencies=[Depends(require_tour_planner)]
)


@router.get("/{destination}")
def get_tour_allocation(
    destination: Destination, db: SessionDep, event_id: str | None = None
) -> TourAllocationWorkspace:
    result = plans.workspace(db, destination, event_id)
    matched = [p for p in result.candidates if p.sevadar_id is not None]
    if matched:
        # Same SIMS evidence as the EOI list; batch IDs rather than querying each row.
        # Pool and Attendance Register are administrative groupings, not prior roles.
        paths = {
            k: path
            for k, path in eoi._seva_area_paths(db).items()
            if not path.excluded
            and not any(
                (part or "").strip().casefold() == "pool"
                for part in (path.category, path.area, path.sub_area)
            )
        }
        local_dates = {c: centre_today(db, c) for c in {p.source_centre_id for p in matched}}
        groups: dict[date, list[TourAllocationCandidate]] = defaultdict(list)
        for person in matched:
            groups[local_dates[person.source_centre_id]].append(person)
        for today, people in groups.items():
            start, _ = eoi._attendance_window("12m", None, None, today)
            for i in range(0, len(people), 500):
                batch = people[i : i + 500]
                ids = {person.sevadar_id for person in batch if person.sevadar_id is not None}
                attendance = eoi._attendance_by_sevadar(db, ids, "all", (start, today))
                seva = eoi._existing_seva_by_sevadar(db, ids, paths, today, started_only=True)
                prior = eoi._last_tour_seva_by_sevadar(db, ids, paths, planning_as_of=today)
                for person in batch:
                    if person.sevadar_id is None:
                        continue
                    person.attendance_12m = attendance.get(person.sevadar_id, 0)
                    person.existing_seva = seva.get(person.sevadar_id, [])
                    person.last_tour_seva = prior.get(person.sevadar_id)
        by_submission = {p.submission_id: p for p in matched}
        for draft in result.assignments:
            p = by_submission.get(draft.submission_id)
            if p and draft.eligible and draft.sevadar_id == p.sevadar_id:
                draft.attendance_12m, draft.existing_seva, draft.last_tour_seva = (
                    p.attendance_12m,
                    p.existing_seva,
                    p.last_tour_seva,
                )
    return result


@router.post("/{destination}/{event_id}/assignments", status_code=204)
def create_tour_allocation(
    destination: Destination,
    event_id: str,
    body: TourAllocationCreate,
    db: SessionDep,
    user: CurrentUser,
) -> None:
    with plans.mutation(db, destination, event_id) as event:
        plans.add(
            db,
            destination,
            event,
            [body.submission_id],
            body.target_id,
            body.kind,
            body.notes,
            user.id,
        )


@router.post("/{destination}/{event_id}/assignments/bulk", status_code=204)
def bulk_create_tour_allocations(
    destination: Destination,
    event_id: str,
    body: TourAllocationBulkCreate,
    db: SessionDep,
    user: CurrentUser,
) -> None:
    with plans.mutation(db, destination, event_id) as event:
        plans.add(
            db,
            destination,
            event,
            body.submission_ids,
            body.target_id,
            body.kind,
            body.notes,
            user.id,
        )


@router.put("/{destination}/{event_id}/assignments/{assignment_id}", status_code=204)
def update_tour_allocation(
    destination: Destination,
    event_id: str,
    assignment_id: str,
    body: TourAllocationUpdate,
    db: SessionDep,
    user: CurrentUser,
) -> None:
    with plans.mutation(db, destination, event_id) as event:
        plans.revise(
            db,
            destination,
            event,
            assignment_id,
            body.version,
            body.target_id,
            body.kind,
            body.notes,
            user.id,
        )


@router.delete("/{destination}/{event_id}/assignments/{assignment_id}", status_code=204)
def delete_tour_allocation(
    destination: Destination,
    event_id: str,
    assignment_id: str,
    version: Annotated[int, Query(ge=1)],
    db: SessionDep,
    user: CurrentUser,
) -> None:
    with plans.mutation(db, destination, event_id) as event:
        plans.remove(db, event, assignment_id, version, user.id)
