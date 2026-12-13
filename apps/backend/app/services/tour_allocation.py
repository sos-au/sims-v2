"""Manual, event-scoped allocation plans over the live Tour EOI mirror.

Planning never writes operational Seva. A plan survives source withdrawal, is
flagged for review, and cannot be edited until the original EOI qualifies again.
"""

import re
from collections import Counter
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import date, datetime

from fastapi import HTTPException
from sqlalchemy import func, update
from sqlalchemy import select as sa_select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlmodel import Session, col, select

from app.core.config import Settings
from app.core.time import centre_today, utc_now
from app.core.tour_eoi_identity import identity_digest_v1, verified_reference_hash
from app.models.centre import Centre
from app.models.sangat import Sangat
from app.models.seva_area import MASTER_TOUR_EVENT_TYPE_CODE, Event, EventType
from app.models.seva_demand import SevaDemand
from app.models.sevadar import Sevadar
from app.models.tour_allocation import (
    TOUR_ROLES_BY_HOST,
    TourAllocation,
    TourAllocationCandidate,
    TourAllocationContact,
    TourAllocationEvent,
    TourAllocationRead,
    TourAllocationRole,
    TourAllocationSetup,
    TourAllocationStarted,
    TourAllocationTarget,
    TourAllocationWorkspace,
    TourEventSevaDay,
)
from app.models.tour_eoi import TourEoiSubmission
from app.services import audit_service, seva_demand, tour_allocation_contacts
from app.services.auth import EffectiveAccess
from app.services.tour_allocation_candidates import (
    HOST_TOURS,
    AllocationCandidate,
    Destination,
    candidates,
    host_centre,
    source_destination,
    unique_host_centre_code,
)
from app.services.tour_allocation_identity import draft_guard, effective_person
from app.services.tour_eoi_availability_dates import enrich_candidate_dates
from app.services.tour_eoi_settings import effective_settings


def permitted_hosts(
    db: Session, access: EffectiveAccess, config: Settings | None = None
) -> dict[Destination, str]:
    """Only actual active event hosts count; a contributing source is not its host."""
    config = config or effective_settings(db)
    return {
        destination: host_id
        for destination in HOST_TOURS
        if (host_id := _allowed_host_id(db, destination, config, access)) is not None
    }


def _allowed_host_id(
    db: Session, destination: Destination, config: Settings, access: EffectiveAccess
) -> str | None:
    if (
        not access.can_plan_tours_nationally
        and unique_host_centre_code(destination, config) is None
    ):
        return None
    centre = host_centre(db, destination, config)
    return centre.id if centre and access.can_plan_tour_for(centre.id) else None


def _require_host(
    db: Session, destination: Destination, config: Settings, access: EffectiveAccess
) -> str | None:
    host_id = _allowed_host_id(db, destination, config, access)
    if host_id is None and not access.can_plan_tours_nationally:
        raise HTTPException(403, "You do not have tour planning access to this host.")
    return host_id  # Preserve the empty setup view for national planners when no host exists.


def _events(
    db: Session,
    host_id: str | None,
    *,
    event_id: str | None = None,
    lock: bool = False,
) -> Sequence[Event]:
    if host_id is None:
        return []
    query = (
        select(Event)
        .join(EventType, col(EventType.id) == col(Event.event_type_id))
        .where(
            Event.centre_id == host_id,
            col(EventType.is_active).is_(True),
            EventType.code == MASTER_TOUR_EVENT_TYPE_CODE,
        )
        .order_by(col(Event.start_date).desc(), Event.name, Event.id)
    )
    if event_id is not None:
        query = query.where(Event.id == event_id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return db.exec(query).all()


def _archived(event: Event, today: date) -> bool:
    if not event.is_active:
        return True
    if end := event.end_date or event.start_date:
        return end < today
    # Imported Master Tour events sometimes have only a year in their name.
    years = re.findall(r"\b(?:19|20)\d{2}\b", event.name)
    return bool(years and int(years[-1]) < today.year)


def _event(rows: Sequence[Event], event_id: str) -> Event:
    for row in rows:
        if row.id == event_id:
            return row
    raise HTTPException(404, "Active Master Tour event not found for this destination.")


def readable_event(
    db: Session, destination: Destination, event_id: str, access: EffectiveAccess
) -> Event:
    """Same host boundary for current and historical operational rosters."""
    host_id = _require_host(db, destination, effective_settings(db), access)
    return _event(_events(db, host_id, event_id=event_id), event_id)


def _digest(row: TourEoiSubmission) -> str:
    return identity_digest_v1(
        row.centre_id,
        row.location_slug,
        row.form_id,
        row.identity_mode,
        row.external_reference_id,
        row.initials,
        row.guest_name,
    )


def _same_applicant(
    plan: TourAllocation,
    row: TourEoiSubmission | None,
    contact: TourAllocationContact | None = None,
) -> bool:
    person = effective_person(row, contact)
    guard = plan.observed_person_hash or draft_guard(plan, contact)
    return bool(
        row
        and plan.identity_hash
        and plan.identity_hash == _digest(row)
        and (guard is None or (person is not None and guard == identity_digest_v1(person)))
        and (not plan.person_pinned or (plan.sevadar_id is not None and plan.sevadar_id == person))
    )


def _known_person(
    plan: TourAllocation, row: TourEoiSubmission | None, contact: TourAllocationContact | None
) -> str | None:
    # A pinned person keeps their old slot reserved until explicitly released.
    # An unpinned submission can gain a real SIMS match between planner visits.
    if plan.person_pinned:
        return plan.sevadar_id
    if _same_applicant(plan, row, contact):
        return effective_person(row, contact)
    return None


def _event_drafts(db: Session, event_id: str):
    return db.execute(
        sa_select(
            TourAllocation, TourEoiSubmission, TourAllocationContact, col(SevaDemand.seva_area_id)
        )
        .select_from(TourAllocation)
        .join(SevaDemand, col(SevaDemand.id) == col(TourAllocation.target_id))
        .outerjoin(
            TourEoiSubmission, col(TourEoiSubmission.id) == col(TourAllocation.submission_id)
        )
        .outerjoin(
            TourAllocationContact,
            col(TourAllocationContact.submission_id) == col(TourAllocation.submission_id),
        )
        .where(col(TourAllocation.event_id) == event_id)
        .order_by(TourAllocation.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()


def seal_new_matches(db: Session, matches: dict[str, TourEoiSubmission]) -> None:
    """Freeze the first local identity acquired by an existing EOI-only draft.

    This is evidence only. Never merge drafts or reject a legitimate mirror refresh
    when a newly identified person has two conflicting historical placements.
    """
    if not matches:
        return
    for plan, contact in db.exec(
        select(TourAllocation, TourAllocationContact)
        .outerjoin(
            TourAllocationContact,
            col(TourAllocationContact.submission_id) == col(TourAllocation.submission_id),
        )
        .where(
            col(TourAllocation.submission_id).in_(matches.keys()),
            col(TourAllocation.person_pinned).is_(False),
            col(TourAllocation.observed_person_hash).is_(None),
        )
        .order_by(TourAllocation.id)
        .with_for_update()
    ):
        row = matches[plan.submission_id]
        if row.sevadar_id and _same_applicant(plan, row, contact):
            plan.observed_person_hash = identity_digest_v1(row.sevadar_id)
            plan.version += 1
            plan.updated_at = utc_now()
            db.add(plan)


def seal_removed_contacts(db: Session, submission_ids: list[str]) -> None:
    """A mirror delete cascades its private contacts. Preserve only the irreversible
    person guard of an already-saved, previously EOI-only draft before that happens.
    All visible placement fields, including the nullable person FK, remain untouched.
    """
    for i in range(0, len(submission_ids), 500):
        for plan, guard in db.exec(
            select(TourAllocation, TourAllocationContact.last_confirmed_person_hash)
            .join(
                TourAllocationContact,
                col(TourAllocationContact.submission_id) == col(TourAllocation.submission_id),
            )
            .where(
                col(TourAllocation.submission_id).in_(submission_ids[i : i + 500]),
                col(TourAllocation.person_pinned).is_(False),
                col(TourAllocation.observed_person_hash).is_(None),
                col(TourAllocationContact.last_confirmed_person_hash).is_not(None),
                col(TourAllocation.created_at) <= col(TourAllocationContact.last_confirmed_at),
            )
            .order_by(TourAllocation.id)
            .with_for_update()
        ):
            plan.observed_person_hash = guard
            db.add(plan)


def _check_slot(
    all_drafts,
    submission_id: str,
    person_id: str | None,
    area_id: str,
    *,
    verified_reference: str | None,
    exclude: str | None = None,
) -> None:
    person_hash = identity_digest_v1(person_id) if person_id else None
    for draft, row, contact, assigned_area in all_drafts:
        if draft.id == exclude or assigned_area != area_id:
            continue
        if (
            draft.submission_id == submission_id
            or (
                verified_reference is not None
                and draft.verified_reference_hash == verified_reference
            )
            or (person_id is not None and _known_person(draft, row, contact) == person_id)
            or (person_hash is not None and draft.observed_person_hash == person_hash)
            or (person_hash is not None and draft_guard(draft, contact) == person_hash)
        ):
            raise HTTPException(
                409,
                "This EOI or its linked sevadar already has a placement in this area.",
            )


def _source_rows(db: Session, ids: list[str]) -> dict[str, TourEoiSubmission]:
    return {
        r.id: r
        for r in db.exec(
            select(TourEoiSubmission)
            .where(col(TourEoiSubmission.id).in_(ids))
            .order_by(TourEoiSubmission.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
    }


def _current_source(
    row: TourEoiSubmission,
    person: AllocationCandidate | TourAllocationCandidate,
    destination: Destination,
    contact: TourAllocationContact | None,
) -> bool:
    # Check the locking read too. Under REPEATABLE READ a candidate query can see
    # an earlier snapshot than the locked row after waiting for a concurrent sync.
    return (
        row.snapshot_present
        and row.access_active
        and row.availability in {"yes", "partial"}
        and source_destination(row.location_slug) == destination
        and row.identity_mode == person.identity_mode
        and effective_person(row, contact) == person.sevadar_id
        and (
            (row.match_status == "NOT_FOUND" and row.sevadar_id is None)
            or (row.match_status == "MATCHED" and row.sevadar_id is not None)
        )
        and (
            not contact
            or not contact.confirmed_sevadar_id
            or (
                contact.confirmed_host == destination
                and contact.confirmed_sevadar_id == person.sevadar_id
            )
        )
    )


def _locked_contacts(db: Session, ids: list[str]) -> dict[str, TourAllocationContact]:
    contacts = {
        c.submission_id: c
        for c in db.exec(
            select(TourAllocationContact)
            .where(col(TourAllocationContact.submission_id).in_(ids))
            .order_by(TourAllocationContact.submission_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    }
    # A candidate query may see an earlier MySQL REPEATABLE READ snapshot than the
    # locking reads above. Recheck the confirmed profile at the point a draft is written.
    confirmed = {c.confirmed_sevadar_id for c in contacts.values() if c.confirmed_sevadar_id}
    if confirmed:
        query = (
            select(Sevadar.id)
            .join(Sangat, col(Sangat.id) == col(Sevadar.sangat_id))
            .join(Centre, col(Centre.id) == col(Sangat.centre_id))
            .where(col(Sevadar.id).in_(confirmed), col(Centre.is_active).is_(True))
        )
        eligible = set(db.exec(query.order_by(Sevadar.id).with_for_update()))
        if eligible != confirmed:
            raise HTTPException(409, "A confirmed SIMS profile is no longer eligible.")
    return contacts


def pin_submission(db: Session, submission: TourEoiSubmission, sevadar_id: str | None) -> None:
    """Atomically attach/detach existing plans during an explicit identity review.

    The caller has locked the source and audits the identity change. No plan is
    copied or removed; making a different known person's plan requires review.
    """
    plans = db.exec(
        select(TourAllocation)
        .where(TourAllocation.submission_id == submission.id)
        .order_by(TourAllocation.event_id, TourAllocation.id)
        .with_for_update()
    ).all()
    if not plans:
        return
    trail = _locked_contacts(db, [submission.id]).get(submission.id)
    if (
        sevadar_id
        and trail
        and any(
            (guard := draft_guard(p, trail)) and guard != identity_digest_v1(sevadar_id)
            for p in plans
        )
    ):
        raise HTTPException(409, "A saved placement belongs to a different confirmed profile.")
    if submission.sevadar_id and sevadar_id and submission.sevadar_id != sevadar_id:
        raise HTTPException(
            409, "Unlink and review the existing plans before changing the matched sevadar."
        )
    for event_id in sorted({p.event_id for p in plans}):
        event_plans = _event_drafts(db, event_id)
        assigned_areas = {plan.id: area for plan, _, _, area in event_plans}
        for p in plans:
            if p.event_id != event_id:
                continue
            if sevadar_id is not None and (
                p.identity_hash != _digest(submission)
                or (p.person_pinned and p.sevadar_id != sevadar_id)
            ):
                raise HTTPException(
                    409, "The identity of a planned EOI changed. Review the existing plan."
                )
            if sevadar_id:
                if p.observed_person_hash and p.observed_person_hash != identity_digest_v1(
                    sevadar_id
                ):
                    raise HTTPException(409, "The planned EOI was linked to a different sevadar.")
                _check_slot(
                    event_plans,
                    p.submission_id,
                    sevadar_id,
                    assigned_areas[p.id],
                    verified_reference=p.verified_reference_hash,
                    exclude=p.id,
                )
            p.sevadar_id, p.person_pinned = sevadar_id, sevadar_id is not None
            p.observed_person_hash = None
            p.version += 1
            p.updated_at = utc_now()
            db.add(p)


def setup(
    db: Session, destination: Destination, access: EffectiveAccess, config: Settings | None = None
) -> TourAllocationSetup:
    """Discover host events without querying the applicant pool or loading any drafts."""
    config = config or effective_settings(db)
    events = _events(db, _require_host(db, destination, config, access))
    today = centre_today(db, events[0].centre_id) if events else None
    archived = {e.id for e in events if today and _archived(e, today)}
    if archived:
        with_history = set(
            db.exec(
                select(TourAllocation.event_id)
                .where(col(TourAllocation.event_id).in_(archived))
                .distinct()
            ).all()
        )
        with_history.update(
            db.exec(
                select(TourEventSevaDay.event_id)
                .where(col(TourEventSevaDay.event_id).in_(archived))
                .distinct()
            ).all()
        )
        events = [e for e in events if e.id not in archived or e.id in with_history]
    live = [e for e in events if e.id not in archived]
    return TourAllocationSetup(
        configured_sources=[
            s for s, _ in config.tour_eoi_location_centres if source_destination(s) == destination
        ],
        guest_feed_enabled=config.TOUR_EOI_INCLUDE_GUESTS,
        events=[
            TourAllocationEvent(
                id=e.id,
                name=e.name,
                archived=e.id in archived,
                start_date=e.start_date,
                end_date=e.end_date,
            )
            for e in events
        ],
        event_id=live[0].id if len(live) == 1 else None,
    )


def started(db: Session, access: EffectiveAccess) -> list[TourAllocationStarted]:
    """Active tour plans with recorded work, ordered by the last surviving edit."""
    live: list[tuple[Destination, Event]] = []
    for host, host_id in permitted_hosts(db, access).items():
        events = _events(db, host_id)
        if events:
            today = centre_today(db, events[0].centre_id)
            live.extend((host, event) for event in events if not _archived(event, today))
    ids = {event.id for _, event in live}
    if not ids:
        return []

    # Aggregate independently: joining raw demands and placements by event
    # would produce M×N rows, leaking incorrect counts into the catalogue.
    demand = {
        key: (count, changed)
        for key, count, changed in db.exec(
            select(SevaDemand.event_id, func.count(), func.max(SevaDemand.updated_at))
            .where(col(SevaDemand.event_id).in_(ids), col(SevaDemand.deleted_at).is_(None))
            .group_by(SevaDemand.event_id)
        )
    }
    placements = {
        key: (count, changed)
        for key, count, changed in db.exec(
            select(TourAllocation.event_id, func.count(), func.max(TourAllocation.updated_at))
            .where(col(TourAllocation.event_id).in_(ids))
            .group_by(TourAllocation.event_id)
        )
    }
    entries: list[tuple[datetime, TourAllocationStarted]] = []
    event_seva_edits = dict(
        db.exec(
            select(TourEventSevaDay.event_id, func.max(TourEventSevaDay.created_at))
            .where(col(TourEventSevaDay.event_id).in_(ids))
            .group_by(TourEventSevaDay.event_id)
        ).all()
    )
    for host, event in live:
        area_count, area_edit = demand.get(event.id, (0, None))
        placement_count, plan_edit = placements.get(event.id, (0, None))
        last_work = max(
            (d for d in (area_edit, plan_edit, event_seva_edits.get(event.id)) if d is not None),
            default=None,
        )
        if last_work is not None:
            entries.append(
                (
                    last_work,
                    TourAllocationStarted(
                        host=host,
                        event_id=event.id,
                        event_name=event.name,
                        placement_count=placement_count,
                        area_count=area_count,
                    ),
                )
            )
    entries.sort(
        key=lambda e: (-e[0].timestamp(), e[1].host, e[1].event_name.casefold(), e[1].event_id)
    )
    return [entry for _, entry in entries]


def workspace(
    db: Session,
    destination: Destination,
    event_id: str | None,
    *,
    access: EffectiveAccess,
    include_availability_dates: bool = False,
) -> TourAllocationWorkspace:
    config = effective_settings(db)
    metadata = setup(db, destination, access, config)
    selected = event_id if event_id is not None else metadata.event_id
    if selected is not None and selected not in {e.id for e in metadata.events}:
        raise HTTPException(404, "Active Master Tour event not found for this destination.")
    event_id = selected
    result = TourAllocationWorkspace(
        **metadata.model_dump(exclude={"event_id"}),
        event_id=event_id,
        # setup() has already enforced the destination's host planning grant.
        can_publish_event_seva=any(e.id == selected and not e.archived for e in metadata.events),
        candidates=[],
        targets=[],
        assignments=[],
    )
    if event_id is None:
        return result
    archived = {e.id for e in metadata.events if e.archived}
    event = db.get(Event, event_id) if event_id not in archived else None
    if event is not None:
        result.can_review_availability = access.can_plan_tour_for(
            event.centre_id
        ) and "reports.allocation.export" in access.permissions_for(event.centre_id)
    people = [
        TourAllocationCandidate.model_validate(person)
        for person in candidates(db, destination, config=config)
    ]
    tour_allocation_contacts.enrich_contacts(db, people, access, config)
    people.sort(key=lambda p: (p.display_name.casefold(), p.submission_id))
    if event_id not in archived:
        result.candidates = people
        if include_availability_dates and event is not None:
            result.availability_dates = enrich_candidate_dates(db, people, event, config)
    planned = db.execute(
        sa_select(
            TourAllocation,
            TourEoiSubmission,
            TourAllocationContact,
            col(Centre.name),
            col(Sangat.first_name),
            col(Sangat.last_name),
            col(Sangat.centre_id),
        )
        .join(Centre, col(Centre.id) == col(TourAllocation.source_centre_id))
        .outerjoin(
            TourEoiSubmission, col(TourEoiSubmission.id) == col(TourAllocation.submission_id)
        )
        .outerjoin(
            TourAllocationContact,
            col(TourAllocationContact.submission_id) == col(TourAllocation.submission_id),
        )
        .outerjoin(Sevadar, col(Sevadar.id) == col(TourAllocation.sevadar_id))
        .outerjoin(Sangat, col(Sangat.id) == col(Sevadar.sangat_id))
        .where(TourAllocation.event_id == event_id)
        .order_by(TourAllocation.created_at, TourAllocation.id)
    ).all()
    counts = Counter(row[0].target_id for row in planned)
    demand = db.exec(select(SevaDemand).where(SevaDemand.event_id == event_id)).all()
    area_cache = seva_demand._load_area_cache(db, {d.seva_area_id for d in demand})
    target_names: dict[str, tuple[str, str | None]] = {}
    for d in demand:
        path = seva_demand.to_read(db, d, "", area_cache)
        parts = [path.category_name, path.area_name]
        if path.sub_area_id != path.area_id:
            parts.append(path.sub_area_name)
        label = " / ".join(p for p in parts if p)
        # A leaf's own name can contain " / ". Keep it alongside the breadcrumb
        # even for retired targets, which are still referenced by saved plans.
        sub_area_name = path.sub_area_name or path.area_name or path.category_name
        target_names[d.id] = (label, sub_area_name)
        if d.deleted_at is None:
            result.targets.append(
                TourAllocationTarget(
                    id=d.id,
                    label=label,
                    sub_area_name=sub_area_name,
                    required_count=d.required_count,
                    assigned_count=counts[d.id],
                    notes=(d.notes or "").strip() or None,
                )
            )
    result.targets.sort(key=lambda t: (t.label.casefold(), t.id))
    pool = {p.submission_id: p for p in people}
    # An area may gain a new capacity target after the old one is retired.
    # Compare the leaf itself, so a draft cannot reserve the same seva twice.
    areas = {d.id: d.seva_area_id for d in demand}
    known_areas: Counter[tuple[str, str]] = Counter()
    for plan, sub, contact, *_ in planned:
        known = _known_person(plan, sub, contact)
        person_key = (
            plan.observed_person_hash
            or draft_guard(plan, contact)
            or (identity_digest_v1(known) if known else None)
        )
        for key in (person_key, plan.verified_reference_hash, f"eoi:{plan.submission_id}"):
            if key:
                known_areas[key, areas[plan.target_id]] += 1
    for plan, sub, contact, centre_name, first, last, home_id in planned:
        person = pool.get(plan.submission_id) if _same_applicant(plan, sub, contact) else None
        known = _known_person(plan, sub, contact)
        person_key = (
            plan.observed_person_hash
            or draft_guard(plan, contact)
            or (identity_digest_v1(known) if known else None)
        )
        collision = any(
            known_areas[key, areas[plan.target_id]] > 1
            for key in (person_key, plan.verified_reference_hash, f"eoi:{plan.submission_id}")
            if key
        )
        eligible = bool(person and not collision)
        # Keeping a draft removable after withdrawal or an identity change is
        # not permission to keep looking up the former applicant's SIMS profile.
        profile_readable = bool(home_id and "sevadar.read" in access.permissions_for(home_id))
        fallback = f"Former applicant (EOI {plan.submission_id[-8:]})"
        if profile_readable and home_id == plan.source_centre_id:
            fallback = " ".join(part for part in (first, last) if part) or fallback
        target_label, sub_area_name = target_names[plan.target_id]
        draft = TourAllocationRead(
            id=plan.id,
            submission_id=plan.submission_id,
            sevadar_id=known if eligible or profile_readable else None,
            display_name=person.display_name
            if person and (eligible or profile_readable)
            else fallback,
            source_location_slug=plan.source_location_slug
            or (person.source_location_slug if person else None),
            source_centre_name=person.source_centre_name
            if person
            else (
                plan.source_location_slug.replace("-", " ").title()
                if plan.source_location_slug
                else centre_name
            ),
            eligible=eligible,
            target_id=plan.target_id,
            target_label=target_label,
            sub_area_name=sub_area_name,
            role=plan.role,
            notes=plan.notes,
            version=plan.version,
            reviewed_availability=plan.reviewed_availability
            if result.can_review_availability and eligible
            else None,
            reviewed_tour_available=plan.reviewed_tour_available
            if result.can_review_availability and eligible
            else None,
            reviewed_comment=plan.reviewed_comment
            if result.can_review_availability and eligible
            else None,
        )
        if draft.eligible and person and known == person.sevadar_id:
            draft._photo_profile_id = known
        result.assignments.append(draft)
    return result


@contextmanager
def mutation(
    db: Session, destination: Destination, event_id: str, access: EffectiveAccess
) -> Iterator[tuple[Event, Settings]]:
    """Serialize planners on an event, including SQLite which ignores FOR UPDATE."""
    try:
        if db.get_bind().dialect.name == "sqlite":
            # Reserve the writer before any read/validate/write sequence.
            db.execute(
                update(TourAllocation)
                .where(TourAllocation.id == "")
                .values(version=TourAllocation.version)
            )
        config = effective_settings(db)
        host_id = _require_host(db, destination, config, access)
        event = _event(_events(db, host_id, event_id=event_id, lock=True), event_id)
        if _archived(event, centre_today(db, event.centre_id)):
            raise HTTPException(409, "This Master Tour event is archived; its plan is read-only.")
        yield event, config
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            409, "A conflicting allocation already exists. Refresh the plan."
        ) from exc
    except OperationalError as exc:
        db.rollback()
        # Do not mask a database outage as an ordinary user conflict.
        if getattr(exc.orig, "sqlite_errorname", "").startswith("SQLITE_BUSY") or (
            exc.orig and exc.orig.args and exc.orig.args[0] in (1205, 1213)
        ):
            raise HTTPException(
                409, "The plan changed concurrently. Please refresh and retry."
            ) from exc
        raise
    except Exception:
        db.rollback()
        raise


def _capacity(
    db: Session, event: Event, target_id: str, *, needed: int, exclude: str | None = None
) -> str:
    target = db.exec(
        select(SevaDemand)
        .where(
            SevaDemand.id == target_id,
            SevaDemand.event_id == event.id,
            col(SevaDemand.deleted_at).is_(None),
        )
        .with_for_update()
    ).first()
    if target is None:
        raise HTTPException(404, "Capacity target not found for this event.")
    leaf = seva_demand._require_assignable_leaf(db, target.seva_area_id)
    seva_demand._assert_event_area_compatible(event, leaf, db)
    stmt = select(TourAllocation.id).where(TourAllocation.target_id == target.id)
    if exclude:
        stmt = stmt.where(TourAllocation.id != exclude)
    # A locking read sees the preceding writer's commit under MySQL REPEATABLE READ.
    filled = len(db.exec(stmt.with_for_update()).all())
    if filled + needed > target.required_count:
        raise HTTPException(409, "Not enough capacity remaining in this area.")
    return target.seva_area_id


def _validate_role(destination: Destination, role: TourAllocationRole) -> None:
    if role not in TOUR_ROLES_BY_HOST[destination]:
        raise HTTPException(
            422, f"This seva role is not available for {destination.title()} EOI allocations."
        )


def add(
    db: Session,
    destination: Destination,
    event: Event,
    ids: list[str],
    target_id: str,
    notes: str,
    actor_id: str,
    config: Settings,
    *,
    role: TourAllocationRole = TourAllocationRole.SEVADAR,
) -> None:
    _validate_role(destination, role)
    if len(set(ids)) != len(ids):
        raise HTTPException(422, "Select each EOI only once.")
    area_id = _capacity(db, event, target_id, needed=len(ids))
    pool = {
        p.submission_id: p
        for p in candidates(
            db, destination, submission_id=ids[0] if len(ids) == 1 else None, config=config
        )
    }
    if not all(identifier in pool for identifier in ids):
        raise HTTPException(409, "A selected EOI is not eligible for this destination.")
    # Never inspect or lock unrelated contact records on a caller-supplied ID.
    sources = _source_rows(db, ids)
    contacts = _locked_contacts(db, ids)
    drafts = _event_drafts(db, event.id)
    seen_people = set()
    seen_references = set()
    for identifier in ids:
        person = pool.get(identifier)
        source = sources.get(identifier)
        if (
            not person
            or not source
            or not _current_source(source, person, destination, contacts.get(identifier))
        ):
            raise HTTPException(409, "A selected EOI is not eligible for this destination.")
        if any(
            p.submission_id == identifier and not _same_applicant(p, source, c)
            for p, _, c, _ in drafts
        ):
            raise HTTPException(
                409, "The identity of a planned EOI changed. Review the existing plan."
            )
        reference = verified_reference_hash(
            source.location_slug, source.identity_mode, source.external_reference_id
        )
        _check_slot(drafts, identifier, person.sevadar_id, area_id, verified_reference=reference)
        if reference:
            if reference in seen_references:
                raise HTTPException(
                    409, "Two selected EOIs represent the same verified participant."
                )
            seen_references.add(reference)
        if person.sevadar_id is not None:
            if person.sevadar_id in seen_people:
                raise HTTPException(409, "Two selected EOIs represent the same SIMS sevadar.")
            seen_people.add(person.sevadar_id)
        plan = TourAllocation(
            event_id=event.id,
            target_id=target_id,
            role=role,
            notes=notes,
            sevadar_id=person.sevadar_id,
            person_pinned=person.sevadar_id is not None,
            identity_hash=_digest(source),
            source_location_slug=source.location_slug,
            verified_reference_hash=reference,
            source_centre_id=person.source_centre_id,
            submission_id=person.submission_id,
            created_by=actor_id,
            updated_by=actor_id,
        )
        db.add(plan)
        audit_service.record_registered(
            db,
            action="tour_allocation.create",
            entity_type="tour_eoi_allocation",
            entity_id=plan.id,
            actor_id=actor_id,
            centre_id=event.centre_id,
            field="target_id",
            new_value=target_id,
            subject_version=1,
        )
        if role != TourAllocationRole.SEVADAR:
            audit_service.record_registered(
                db,
                action="tour_allocation.create",
                entity_type="tour_eoi_allocation",
                entity_id=plan.id,
                actor_id=actor_id,
                centre_id=event.centre_id,
                field="role",
                new_value=role.value,
                subject_version=1,
            )


def _assignment(db: Session, event: Event, plan_id: str, version: int) -> TourAllocation:
    plan = db.exec(
        select(TourAllocation)
        .where(TourAllocation.id == plan_id, TourAllocation.event_id == event.id)
        .with_for_update()
    ).first()
    if plan is None:
        raise HTTPException(404, "Assignment not found for this event.")
    if plan.version != version:
        raise HTTPException(409, "Another planner changed this assignment. Refresh and try again.")
    return plan


def revise(
    db: Session,
    destination: Destination,
    event: Event,
    plan_id: str,
    version: int,
    target_id: str,
    notes: str,
    actor_id: str,
    config: Settings,
    *,
    role: TourAllocationRole | None = None,
) -> None:
    plan = _assignment(db, event, plan_id, version)
    if role is not None:
        _validate_role(destination, role)
    source = _source_rows(db, [plan.submission_id]).get(plan.submission_id)
    contact = _locked_contacts(db, [plan.submission_id]).get(plan.submission_id)
    people = candidates(db, destination, submission_id=plan.submission_id, config=config)
    if (
        not _same_applicant(plan, source, contact)
        or not people
        or not source
        or not _current_source(source, people[0], destination, contact)
    ):
        raise HTTPException(409, "This assignment's original EOI is no longer eligible.")
    person = people[0]
    area_id = _capacity(db, event, target_id, needed=1, exclude=plan.id)
    _check_slot(
        _event_drafts(db, event.id),
        plan.submission_id,
        person.sevadar_id,
        area_id,
        verified_reference=plan.verified_reference_hash,
        exclude=plan.id,
    )
    previous_target, previous_role = plan.target_id, plan.role
    plan.target_id, plan.notes, plan.role = target_id, notes, role or previous_role
    plan.sevadar_id, plan.person_pinned = person.sevadar_id, person.sevadar_id is not None
    plan.updated_by, plan.updated_at, plan.version = actor_id, utc_now(), version + 1
    db.add(plan)
    changes = []
    if previous_role != plan.role:
        changes.append(("role", previous_role.value, plan.role.value))
    if previous_target != target_id or not changes:
        changes.append(("target_id", previous_target, target_id))
    for field, old, new in changes:
        audit_service.record_registered(
            db,
            action="tour_allocation.update",
            entity_type="tour_eoi_allocation",
            entity_id=plan.id,
            actor_id=actor_id,
            centre_id=event.centre_id,
            field=field,
            old_value=old,
            new_value=new,
            subject_version=plan.version,
        )


def remove(
    db: Session,
    event: Event,
    plan_id: str,
    version: int,
    actor_id: str,
    *,
    target_id: str | None = None,
) -> None:
    plan = _assignment(db, event, plan_id, version)
    if target_id is not None and plan.target_id != target_id:
        raise HTTPException(409, "This allocation is not in the selected area. Refresh and review.")
    audit_service.record_registered(
        db,
        action="tour_allocation.remove",
        entity_type="tour_eoi_allocation",
        entity_id=plan.id,
        actor_id=actor_id,
        centre_id=event.centre_id,
        field="target_id",
        old_value=plan.target_id,
        subject_version=version + 1,
    )
    db.delete(plan)
