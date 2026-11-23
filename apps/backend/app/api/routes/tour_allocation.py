"""National Tour EOI planners' workspace; all writes are planning drafts."""

from collections import defaultdict
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import Session, col, select

from app.api.deps import CurrentAccess, CurrentUser, SessionDep
from app.api.routes import tour_eoi as eoi
from app.core.time import centre_today
from app.models.file import File
from app.models.sangat import Sangat
from app.models.seva_area import Event
from app.models.sevadar import Sevadar
from app.models.tour_allocation import (
    TourAllocationBulkCreate,
    TourAllocationCandidate,
    TourAllocationCreate,
    TourAllocationSetup,
    TourAllocationStarted,
    TourAllocationUpdate,
    TourAllocationWorkspace,
)
from app.services import tour_allocation as plans
from app.services.auth import EffectiveAccess
from app.services.files import photo_url
from app.services.tour_allocation_candidates import Destination


def require_tour_planner(access: CurrentAccess) -> None:
    if not access.can_plan_tours:
        raise HTTPException(
            403, "Tour allocation requires a national administrator with tour permissions."
        )


router = APIRouter(
    prefix="/tour-eoi/allocation", tags=["tour-eoi"], dependencies=[Depends(require_tour_planner)]
)


@router.get("/started")
def get_started_tour_allocations(db: SessionDep) -> list[TourAllocationStarted]:
    return plans.started(db)


@router.get("/{destination}/setup")
def get_tour_allocation_setup(destination: Destination, db: SessionDep) -> TourAllocationSetup:
    return plans.setup(db, destination)


def _photo_urls(db: Session, ids: set[str], access: EffectiveAccess) -> dict[str, str | None]:
    # Apply the normal sevadar read permission at the person's actual centre. A
    # pointer to another person's file, a document or a retired photo is not a
    # headshot; keep these null. The files endpoint independently guards access.
    rows = db.exec(
        select(Sevadar.id, Sangat.centre_id, File.id)
        .select_from(Sevadar)
        .join(Sangat, col(Sangat.id) == col(Sevadar.sangat_id))
        .join(File, col(File.id) == col(Sevadar.photo_file_id))
        .where(
            col(Sevadar.id).in_(ids),
            File.entity_type == "sevadar",
            File.document_type == "profile_photo",
            col(File.entity_id) == col(Sevadar.id),
            File.variant == "master",
            col(File.deleted_at).is_(None),
        )
    )
    return {
        sevadar_id: photo_url(file_id, "thumbnail")
        for sevadar_id, centre_id, file_id in rows
        if "sevadar.read" in access.permissions_for(centre_id)
    }


@router.get("/{destination}")
def get_tour_allocation(
    destination: Destination, db: SessionDep, access: CurrentAccess, event_id: str | None = None
) -> TourAllocationWorkspace:
    result = plans.workspace(db, destination, event_id)
    matched = [p for p in result.candidates if p.sevadar_id is not None]
    if matched:
        selected = db.get(Event, result.event_id)
        assert selected is not None  # workspace validates the selected event before loading people
        tour_start = eoi._tour_date(selected.start_date, selected.end_date, selected.name)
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
                prior = eoi._last_tour_seva_by_sevadar(
                    db,
                    ids,
                    paths,
                    planning_as_of=today,
                    exclude_event_id=selected.id,
                    before_tour=tour_start,
                )
                photos = _photo_urls(db, ids, access)
                for person in batch:
                    if person.sevadar_id is None:
                        continue
                    person.attendance_12m = attendance.get(person.sevadar_id, 0)
                    person.existing_seva = seva.get(person.sevadar_id, [])
                    person.last_tour_seva = prior.get(person.sevadar_id)
                    person.photo_url = photos.get(person.sevadar_id)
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
