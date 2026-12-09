"""Host-scoped Tour EOI planning workspace; placements are drafts."""

from collections import defaultdict
from datetime import date
from typing import Annotated, NamedTuple

from fastapi import APIRouter, Depends, Form, HTTPException, Query, UploadFile
from fastapi import File as FileParam
from sqlalchemy import String, and_, func, type_coerce
from sqlalchemy import select as sa_select
from sqlmodel import Session, col, select

from app.api.deps import CurrentAccess, CurrentUser, SessionDep
from app.api.routes import tour_eoi as eoi
from app.api.routes.tour_availability import router as spreadsheet_router
from app.core.time import centre_today
from app.models.file import File
from app.models.sangat import Sangat
from app.models.seva import Seva, SevaStatus
from app.models.seva_area import Event
from app.models.sevadar import Sevadar
from app.models.tour_allocation import (
    TourAllocationBulkCreate,
    TourAllocationBulkRemove,
    TourAllocationCandidate,
    TourAllocationCreate,
    TourAllocationSetup,
    TourAllocationStarted,
    TourAllocationUpdate,
    TourAllocationWorkspace,
    TourContactImport,
    TourContactImportResult,
    TourEventSevaDay,
)
from app.models.tour_event_seva import (
    TourEventSevaConfirm,
    TourEventSevaDates,
    TourEventSevaPreview,
    TourEventSevaResult,
    TourEventSevaRoster,
    TourEventSevaRosterItem,
)
from app.services import tour_allocation as plans
from app.services import tour_allocation_contacts as contacts
from app.services import tour_event_seva as publication
from app.services.auth import EffectiveAccess
from app.services.files import photo_url
from app.services.tour_allocation_candidates import Destination
from app.services.tour_contact_sheet import MAX_FILE_BYTES, parse_contact_sheet


def require_tour_planner(access: CurrentAccess) -> None:
    if not access.can_plan_tours:
        raise HTTPException(403, "Tour allocation requires tour planning access.")


def require_national_tour_planner(access: CurrentAccess) -> None:
    """Managing imported contacts and changing profile links are not draft placements."""
    if not access.can_plan_tours_nationally:
        raise HTTPException(403, "Tour contact management requires national tour planning access.")


router = APIRouter(
    prefix="/tour-eoi/allocation", tags=["tour-eoi"], dependencies=[Depends(require_tour_planner)]
)
router.include_router(spreadsheet_router)


@router.get("/hosts")
def get_tour_allocation_hosts(db: SessionDep, access: CurrentAccess) -> list[Destination]:
    return list(plans.permitted_hosts(db, access))


@router.get("/started")
def get_started_tour_allocations(
    db: SessionDep, access: CurrentAccess
) -> list[TourAllocationStarted]:
    return plans.started(db, access)


@router.get("/{destination}/setup")
def get_tour_allocation_setup(
    destination: Destination, db: SessionDep, access: CurrentAccess
) -> TourAllocationSetup:
    return plans.setup(db, destination, access)


@router.get("/{destination}/{event_id}/event-seva")
def list_tour_event_seva(
    destination: Destination,
    event_id: str,
    db: SessionDep,
    access: CurrentAccess,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> TourEventSevaRoster:
    event = plans.readable_event(db, destination, event_id, access)
    day = TourEventSevaDay
    total = db.exec(select(func.count()).select_from(day).where(day.event_id == event.id)).one()
    rows = db.exec(
        select(day)
        .where(day.event_id == event.id)
        .order_by(day.service_date, day.area_label, day.display_name, day.id)
        .offset(offset)
        .limit(limit)
    ).all()
    # The durable fallback is an EOI label, not a name copied from the directory
    # by a potentially more privileged publisher. Recheck profile access on read.
    ids = {row.sevadar_id for row in rows if row.sevadar_id}
    names = (
        {
            sid: " ".join(filter(None, (first, last))).strip()
            for sid, home, first, last in db.exec(
                select(Sevadar.id, Sangat.centre_id, Sangat.first_name, Sangat.last_name)
                .join(Sangat, col(Sangat.id) == col(Sevadar.sangat_id))
                .where(col(Sevadar.id).in_(ids))
            )
            if "sevadar.read" in access.permissions_for(home)
        }
        if ids
        else {}
    )
    linked_ids = {row.seva_id for row in rows if row.seva_id}
    linked = (
        {s.id: s for s in db.exec(select(Seva).where(col(Seva.id).in_(linked_ids)))}
        if linked_ids
        else {}
    )

    def needs_review(row: TourEventSevaDay) -> bool:
        if not row.seva_id:
            return False
        s = linked.get(row.seva_id)
        return (
            s is None
            or s.deleted_at is not None
            or s.status != SevaStatus.ACTIVE
            or s.role != row.role
            or (s.sevadar_id, s.event_id, s.seva_area_id)
            != (row.sevadar_id, row.event_id, row.seva_area_id)
            or (s.start_date is not None and s.start_date > row.service_date)
            or (s.end_date is not None and s.end_date < row.service_date)
        )

    return TourEventSevaRoster(
        total=total,
        items=[
            TourEventSevaRosterItem(
                id=row.id,
                display_name=(names.get(row.sevadar_id) if row.sevadar_id else None)
                or row.display_name,
                source_location_slug=row.source_location_slug,
                seva_area_label=row.area_label,
                role=row.role,
                service_date=row.service_date,
                assignment_kind="profile" if row.seva_id else "event_only",
                needs_review=needs_review(row),
            )
            for row in rows
        ],
    )


@router.post("/{destination}/{event_id}/event-seva/preview")
def preview_tour_event_seva(
    destination: Destination,
    event_id: str,
    body: TourEventSevaDates,
    db: SessionDep,
    access: CurrentAccess,
) -> TourEventSevaPreview:
    return publication.preview(db, destination, event_id, body.dates, access)


@router.post("/{destination}/{event_id}/event-seva/confirm")
def confirm_tour_event_seva(
    destination: Destination,
    event_id: str,
    body: TourEventSevaConfirm,
    db: SessionDep,
    user: CurrentUser,
    access: CurrentAccess,
) -> TourEventSevaResult:
    return publication.confirm(
        db,
        destination,
        event_id,
        body.dates,
        body.preview_token,
        access,
        user.id,
        confirm_replacements=body.confirm_replacements,
    )


@router.post(
    "/{destination}/contacts/import", dependencies=[Depends(require_national_tour_planner)]
)
def import_allocation_contacts(
    destination: Destination, body: TourContactImport, db: SessionDep, user: CurrentUser
) -> TourContactImportResult:
    return contacts.import_contacts(db, destination, body, user.id)


@router.post(
    "/{destination}/contacts/upload", dependencies=[Depends(require_national_tour_planner)]
)
def upload_allocation_contacts(
    destination: Destination,
    db: SessionDep,
    user: CurrentUser,
    location: Annotated[str, Form(min_length=1, max_length=64)],
    file: Annotated[UploadFile, FileParam()],
) -> TourContactImportResult:
    if not location.strip():
        raise HTTPException(422, "Select a source location.")
    rows, lines = parse_contact_sheet(file.filename or "", file.file.read(MAX_FILE_BYTES + 1))
    body = TourContactImport(location=location, rows=rows)
    result = contacts.import_contacts(db, destination, body, user.id)
    # Row diagnostics refer to the actual sheet even when it contains empty lines.
    for issue in result.issues:
        issue.row = lines[issue.row - 2]
    return result


class _ReadableProfile(NamedTuple):
    home_id: str
    photo_url: str | None
    birth_year: int | None
    gender: eoi.GenderFilter | None


def _readable_profiles(
    db: Session, ids: list[str], access: EffectiveAccess
) -> dict[str, _ReadableProfile]:
    # Source form, host event and SIMS home can be three different centres.
    # Evaluate access to history and photos at the person's actual SIMS home.
    result = {}
    for i in range(0, len(ids), 500):
        rows = db.execute(
            sa_select(
                col(Sevadar.id),
                col(Sangat.centre_id),
                col(File.id),
                col(Sevadar.birth_year),
                type_coerce(Sangat.gender, String),
            )
            .select_from(Sevadar)
            .join(Sangat, col(Sangat.id) == col(Sevadar.sangat_id))
            .outerjoin(
                File,
                and_(
                    col(File.id) == col(Sevadar.photo_file_id),
                    File.entity_type == "sevadar",
                    File.document_type == "profile_photo",
                    col(File.entity_id) == col(Sevadar.id),
                    File.variant == "master",
                    col(File.deleted_at).is_(None),
                ),
            )
            .where(col(Sevadar.id).in_(ids[i : i + 500]))
        )
        for sevadar_id, home_id, file_id, birth_year, gender in rows:
            if "sevadar.read" in access.permissions_for(home_id):
                result[sevadar_id] = _ReadableProfile(
                    home_id,
                    photo_url(file_id, "thumbnail") if file_id else None,
                    birth_year,
                    eoi._gender(gender),
                )
    return result


@router.get("/{destination}")
def get_tour_allocation(
    destination: Destination,
    db: SessionDep,
    access: CurrentAccess,
    event_id: str | None = None,
    attendance_period: eoi.AttendancePeriod = "12m",
    attendance_from: date | None = None,
    attendance_to: date | None = None,
) -> TourAllocationWorkspace:
    custom_window = eoi._custom_attendance_window(attendance_period, attendance_from, attendance_to)
    result = plans.workspace(
        db, destination, event_id, access=access, include_availability_dates=True
    )
    matched = [p for p in result.candidates if p.sevadar_id is not None]
    # Archived tours have no candidate rows. Workspace retains the validated
    # profile key for photos, distinct from a draft's historically reserved ID.
    profile_ids = {p.sevadar_id for p in matched if p.sevadar_id is not None} | {
        d._photo_profile_id for d in result.assignments if d._photo_profile_id is not None
    }
    profiles = _readable_profiles(db, sorted(profile_ids), access)
    for draft in result.assignments:
        if draft._photo_profile_id is not None and draft._photo_profile_id in profiles:
            draft.photo_url = profiles[draft._photo_profile_id].photo_url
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
        local_dates = {c: centre_today(db, c) for c in {p.home_id for p in profiles.values()}}
        groups: dict[date, list[TourAllocationCandidate]] = defaultdict(list)
        for person in matched:
            if person.sevadar_id and person.sevadar_id in profiles:
                profile = profiles[person.sevadar_id]
                person.profile_centre_id = profile.home_id
                today = local_dates[profile.home_id]
                person.photo_url = profile.photo_url
                person.age = eoi._age(profile.birth_year, today.year)
                person.gender = profile.gender
                groups[today].append(person)
        for today, people in groups.items():
            if custom_window is not None:
                window = custom_window
            else:
                start, _ = eoi._attendance_window(attendance_period, None, None, today)
                window = (start, today)
            for i in range(0, len(people), 500):
                batch = people[i : i + 500]
                ids = {person.sevadar_id for person in batch if person.sevadar_id is not None}
                attendance = eoi._attendance_by_sevadar(
                    db, ids, "all", window, include_recorded_zeros=True
                )
                seva = eoi._existing_seva_by_sevadar(db, ids, paths, today, started_only=True)
                prior = eoi._last_tour_history_by_sevadar(
                    db,
                    ids,
                    paths,
                    planning_as_of=today,
                    exclude_event_id=selected.id,
                    before_tour=tour_start,
                )
                for person in batch:
                    if person.sevadar_id is None:
                        continue
                    person.attendance_12m = attendance.get(person.sevadar_id)
                    person.existing_seva = seva.get(person.sevadar_id, [])
                    history = prior.get(person.sevadar_id)
                    if tour_start is not None:
                        person.tour_seva_history = history.prior_year_areas if history else []
                    if history is not None:
                        person.last_tour_seva = history.representative
                        person.last_tour_areas = history.areas
        by_submission = {p.submission_id: p for p in matched}
        for draft in result.assignments:
            p = by_submission.get(draft.submission_id)
            if p and draft.eligible and draft.sevadar_id == p.sevadar_id:
                draft.attendance_12m = p.attendance_12m
                draft.existing_seva = p.existing_seva
                draft.last_tour_seva = p.last_tour_seva
                draft.last_tour_areas = p.last_tour_areas
                draft.tour_seva_history = p.tour_seva_history
    return result


@router.post("/{destination}/{event_id}/assignments", status_code=204)
def create_tour_allocation(
    destination: Destination,
    event_id: str,
    body: TourAllocationCreate,
    db: SessionDep,
    user: CurrentUser,
    access: CurrentAccess,
) -> None:
    with plans.mutation(db, destination, event_id, access) as (event, config):
        plans.add(
            db,
            destination,
            event,
            [body.submission_id],
            body.target_id,
            body.notes,
            user.id,
            config,
            role=body.role,
        )


@router.post("/{destination}/{event_id}/assignments/bulk", status_code=204)
def bulk_create_tour_allocations(
    destination: Destination,
    event_id: str,
    body: TourAllocationBulkCreate,
    db: SessionDep,
    user: CurrentUser,
    access: CurrentAccess,
) -> None:
    with plans.mutation(db, destination, event_id, access) as (event, config):
        plans.add(
            db,
            destination,
            event,
            body.submission_ids,
            body.target_id,
            body.notes,
            user.id,
            config,
            role=body.role,
        )


@router.post("/{destination}/{event_id}/assignments/bulk-remove", status_code=204)
def bulk_remove_tour_allocations(
    destination: Destination,
    event_id: str,
    body: TourAllocationBulkRemove,
    db: SessionDep,
    user: CurrentUser,
    access: CurrentAccess,
) -> None:
    with plans.mutation(db, destination, event_id, access) as (event, _config):
        if len({item.id for item in body.assignments}) != len(body.assignments):
            raise HTTPException(422, "Select each allocation only once.")
        for item in body.assignments:
            plans.remove(db, event, item.id, item.version, user.id, target_id=body.target_id)


@router.put("/{destination}/{event_id}/assignments/{assignment_id}", status_code=204)
def update_tour_allocation(
    destination: Destination,
    event_id: str,
    assignment_id: str,
    body: TourAllocationUpdate,
    db: SessionDep,
    user: CurrentUser,
    access: CurrentAccess,
) -> None:
    with plans.mutation(db, destination, event_id, access) as (event, config):
        plans.revise(
            db,
            destination,
            event,
            assignment_id,
            body.version,
            body.target_id,
            body.notes,
            user.id,
            config,
            role=body.role,
        )


@router.delete("/{destination}/{event_id}/assignments/{assignment_id}", status_code=204)
def delete_tour_allocation(
    destination: Destination,
    event_id: str,
    assignment_id: str,
    version: Annotated[int, Query(ge=1)],
    db: SessionDep,
    user: CurrentUser,
    access: CurrentAccess,
) -> None:
    with plans.mutation(db, destination, event_id, access) as (event, _config):
        plans.remove(db, event, assignment_id, version, user.id)
