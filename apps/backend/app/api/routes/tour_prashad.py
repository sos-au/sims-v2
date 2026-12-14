"""Host-scoped Prashad events. Printing and scanning never record attendance."""

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlmodel import select

from app.api.deps import CurrentAccess, CurrentUser, SessionDep
from app.api.routes.tour_allocation import _readable_profiles, require_tour_planner
from app.core.time import utc_now
from app.models.tour_allocation import TourHost
from app.models.tour_prashad import (
    AreaExclusions,
    PassRequest,
    PrashadArea,
    PrashadPass,
    PrashadReport,
    PrashadReportCreate,
    PrashadReportRead,
    PrashadRoster,
    PrashadSession,
    PrashadSevadar,
    RegistrationAction,
    RegistrationRequest,
    ScanRequest,
    SessionCreate,
    SessionInfo,
)
from app.services import tour_allocation as plans
from app.services import tour_prashad as service


def no_cache(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(
    prefix="/tour-prashad/{host}/{event_id}",
    tags=["tour-prashad"],
    dependencies=[Depends(require_tour_planner), Depends(no_cache)],
)


@router.get("")
def list_prashad(
    host: TourHost, event_id: str, db: SessionDep, access: CurrentAccess
) -> list[SessionInfo]:
    event = plans.readable_event(db, host, event_id, access)
    return [
        SessionInfo.model_validate(row, from_attributes=True)
        for row in db.exec(
            select(PrashadSession)
            .where(PrashadSession.event_id == event.id)
            .order_by(PrashadSession.day, PrashadSession.name)
        )
    ]


@router.post("", status_code=201)
def create_prashad(
    host: TourHost,
    event_id: str,
    body: SessionCreate,
    db: SessionDep,
    access: CurrentAccess,
    user: CurrentUser,
) -> SessionInfo:
    with plans.mutation(db, host, event_id, access) as (event, _):
        if (event.start_date and body.day < event.start_date) or (
            event.end_date and body.day > event.end_date
        ):
            raise HTTPException(422, "Choose a day within the selected tour.")
        if db.exec(
            select(PrashadSession).where(
                PrashadSession.event_id == event.id,
                PrashadSession.name == body.name,
                PrashadSession.day == body.day,
            )
        ).first():
            raise HTTPException(409, "A Prashad event already has this name and date.")
        body.excluded_area_ids = service.validate_exclusions(db, event, body.excluded_area_ids, [])
        row = PrashadSession(
            event_id=event.id, created_by=user.id, updated_by=user.id, **body.model_dump()
        )
        db.add(row)
        service.audit(db, event, user.id, row, "create")
        return SessionInfo.model_validate(row, from_attributes=True)


@router.get("/areas")
def available_areas(
    host: TourHost, event_id: str, db: SessionDep, access: CurrentAccess
) -> list[PrashadArea]:
    event = plans.readable_event(db, host, event_id, access)
    return sorted(service.area_map(db, event)[0].values(), key=lambda a: a.name.casefold())


@router.put("/{session_id}/exclusions")
def update_exclusions(
    host: TourHost,
    event_id: str,
    session_id: str,
    body: AreaExclusions,
    db: SessionDep,
    access: CurrentAccess,
    user: CurrentUser,
) -> SessionInfo:
    with plans.mutation(db, host, event_id, access) as (event, _):
        row = service.session_for(db, event, session_id)
        if row.version != body.version:
            raise HTTPException(409, "The exclusions changed. Refresh before editing.")
        row.excluded_area_ids = service.validate_exclusions(
            db, event, body.excluded_area_ids, row.excluded_area_ids
        )
        row.updated_by = user.id
        row.updated_at = utc_now()
        row.version += 1
        service.audit(db, event, user.id, row, "update_exclusions")
        return SessionInfo.model_validate(row, from_attributes=True)


@router.get("/{session_id}")
def prashad_roster(
    host: TourHost, event_id: str, session_id: str, db: SessionDep, access: CurrentAccess
) -> PrashadRoster:
    event = plans.readable_event(db, host, event_id, access)
    session = service.session_for(db, event, session_id)
    people = service.candidates(db, host, event, access, session)
    attendees = service.roster(people, service.registrations(db, session))
    # Only matched SIMS records with home-centre read access have demographics.
    # Family members never inherit their sponsor's age or gender.
    profiles = _readable_profiles(
        db, [p.key[2:] for p in attendees if p.key.startswith("s:")], access
    )
    for person in attendees:
        if not person.key.startswith("s:"):
            continue
        profile = profiles.get(person.key[2:])
        if profile:
            person.gender = profile.gender
            if profile.birth_year and profile.birth_year <= session.day.year:
                person.age = session.day.year - profile.birth_year
    return PrashadRoster(
        session=SessionInfo.model_validate(session, from_attributes=True),
        people=attendees,
        reports=[
            PrashadReportRead.model_validate(report, from_attributes=True)
            for report in db.exec(
                select(PrashadReport)
                .where(PrashadReport.session_id == session.id)
                .order_by(PrashadReport.name)
            )
        ],
    )


def _current_report(db: SessionDep, session_id: str, report_id: str, version: int) -> PrashadReport:
    report = db.get(PrashadReport, report_id)
    if not report or report.session_id != session_id:
        raise HTTPException(404, "Report not found for this Prashad event.")
    if report.version != version:
        raise HTTPException(409, "Another planner changed this report. Refresh and reopen it.")
    return report


@router.post("/{session_id}/reports")
def save_prashad_report(
    host: TourHost,
    event_id: str,
    session_id: str,
    body: PrashadReportRead | PrashadReportCreate,
    db: SessionDep,
    access: CurrentAccess,
    user: CurrentUser,
) -> PrashadReportRead:
    with plans.mutation(db, host, event_id, access) as (event, _):
        session = service.session_for(db, event, session_id)
        if isinstance(body, PrashadReportRead):
            report = _current_report(db, session.id, body.id, body.version)
        else:
            report = PrashadReport(session_id=session.id, created_by=user.id)
        others = db.exec(select(PrashadReport).where(PrashadReport.session_id == session.id))
        if any(r.id != report.id and r.name.casefold() == body.name.casefold() for r in others):
            raise HTTPException(409, "A report with this name already exists for this event.")
        if isinstance(body, PrashadReportRead):
            report.version += 1
        report.name = body.name
        report.settings = body.settings.model_dump()
        report.updated_by = user.id
        report.updated_at = utc_now()
        db.add(report)
        service.audit(db, event, user.id, report, "save_report")
        return PrashadReportRead.model_validate(report, from_attributes=True)


@router.delete("/{session_id}/reports/{report_id}", status_code=204)
def delete_prashad_report(
    host: TourHost,
    event_id: str,
    session_id: str,
    report_id: str,
    version: int,
    db: SessionDep,
    access: CurrentAccess,
    user: CurrentUser,
) -> None:
    with plans.mutation(db, host, event_id, access) as (event, _):
        session = service.session_for(db, event, session_id)
        report = _current_report(db, session.id, report_id, version)
        service.audit(db, event, user.id, report, "delete_report")
        db.delete(report)


@router.get("/{session_id}/sevadars")
def search_prashad_sevadars(
    host: TourHost,
    event_id: str,
    session_id: str,
    db: SessionDep,
    access: CurrentAccess,
    q: str = Query(min_length=1, max_length=100),
) -> list[PrashadSevadar]:
    event = plans.readable_event(db, host, event_id, access)
    session = service.session_for(db, event, session_id)
    if session.mode != "sevadars_and_family":
        raise HTTPException(403, "Family registration is not available for this event.")
    return service.find_sevadars(db, access, service.registrations(db, session), query=q)


@router.post("/{session_id}/register", status_code=204)
def register_prashad(
    host: TourHost,
    event_id: str,
    session_id: str,
    body: RegistrationRequest,
    db: SessionDep,
    access: CurrentAccess,
    user: CurrentUser,
) -> None:
    with plans.mutation(db, host, event_id, access) as (event, _):
        session = service.session_for(db, event, session_id)
        service.register(
            db,
            event,
            session,
            access,
            user.id,
            body,
            service.candidates(db, host, event, access, session),
        )


@router.post("/{session_id}/action", status_code=204)
def change_prashad(
    host: TourHost,
    event_id: str,
    session_id: str,
    body: RegistrationAction,
    db: SessionDep,
    access: CurrentAccess,
    user: CurrentUser,
) -> None:
    with plans.mutation(db, host, event_id, access) as (event, _):
        session = service.session_for(db, event, session_id)
        service.change(
            db,
            event,
            user.id,
            body,
            service.candidates(db, host, event, access, session),
            service.registrations(db, session),
        )


@router.post("/{session_id}/passes")
def print_prashad_passes(
    host: TourHost,
    event_id: str,
    session_id: str,
    body: PassRequest,
    db: SessionDep,
    access: CurrentAccess,
    user: CurrentUser,
) -> list[PrashadPass]:
    with plans.mutation(db, host, event_id, access) as (event, _):
        session = service.session_for(db, event, session_id)
        saved = service.registrations(db, session)
        people = service.candidates(db, host, event, access, session)
        by_id = {r.id: r for r in saved.values()}
        result = []
        for key in dict.fromkeys(body.registration_ids):
            row = by_id.get(key)
            if not row or service.needs_review(row, people, saved):
                raise HTTPException(409, "Check the selected registrations before printing.")
            service.audit(db, event, user.id, row, "print_pass")
            result.append(
                PrashadPass(
                    name=row.name,
                    code=row.pass_code,
                    kind="Sevadar" if row.person_key in people else "Family",
                )
            )
        return result


@router.post("/{session_id}/scan")
def scan_prashad_pass(
    host: TourHost,
    event_id: str,
    session_id: str,
    body: ScanRequest,
    db: SessionDep,
    access: CurrentAccess,
) -> str:
    event = plans.readable_event(db, host, event_id, access)
    session = service.session_for(db, event, session_id)
    return service.resolve_scan(db, event, body.code.strip(), service.registrations(db, session))
