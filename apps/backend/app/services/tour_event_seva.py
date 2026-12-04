"""Explicitly apply reviewed tour drafts to dated event roster places."""

import hashlib
import hmac
import json
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field
from datetime import date

from fastapi import HTTPException
from sqlalchemy import func
from sqlmodel import Session, col, select

from app.core.config import Settings
from app.core.time import centre_timezone, centre_today, utc_now
from app.models.centre import Centre
from app.models.operational_placement import PlacementStatus, SevadarOperationalPlacement
from app.models.sangat import Sangat, SangatStatus
from app.models.seva import Seva, SevaRole, SevaStatus
from app.models.seva_area import Event
from app.models.seva_demand import SevaDemand
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.tour_allocation import TourAllocation, TourAllocationContact, TourEventSevaDay
from app.models.tour_eoi import TourEoiQuestion, TourEoiSubmission
from app.models.tour_event_seva import (
    TourEventSevaPreview,
    TourEventSevaPreviewRow,
    TourEventSevaReplacement,
    TourEventSevaResult,
    TourEventSevaSkippedDate,
)
from app.services import audit_service, seva_demand
from app.services import tour_allocation as plans
from app.services.auth import EffectiveAccess
from app.services.tour_allocation_candidates import Destination, current_source_filter
from app.services.tour_eoi_settings import effective_settings
from app.services.tour_event_dates import day_exclusions
from app.services.tour_event_seva_replacement import (
    PUBLICATION_REASON,
    owned_publications,
    retire_published_days,
)


@dataclass
class _Day:
    plan: TourAllocation
    name: str
    roster_label: str
    area_label: str
    area: str
    person: str | None
    day: date
    limit: int
    ordinary: bool = False
    existing_seva: str | None = None
    already: bool = False
    reason: str | None = None
    replaces: list[TourEventSevaDay] = field(default_factory=list)


def _build(
    db: Session,
    host: Destination,
    event: Event,
    dates: list[date],
    access: EffectiveAccess,
    config: Settings,
    *,
    lock: bool,
) -> tuple[TourEventSevaPreview, list[_Day], dict[str, tuple[Seva, list[TourEventSevaDay]]]]:
    if not 1 <= len(dates) <= 31 or len(set(dates)) != len(dates):
        raise HTTPException(422, "Choose between 1 and 31 distinct event dates.")
    dates = sorted(dates)
    if not event.start_date or not event.end_date:
        raise HTTPException(409, "Set a start and end date on the Master Tour event first.")
    if dates[0] < event.start_date or dates[-1] > event.end_date:
        raise HTTPException(422, "Select dates within this Master Tour event.")
    count = db.exec(
        select(func.count()).select_from(TourAllocation).where(TourAllocation.event_id == event.id)
    ).one()
    if count * len(dates) > 10_000:
        raise HTTPException(422, "More than 10,000 allocation-days. Select fewer dates and retry.")

    # Reuse the planner's collision, source, identity and disclosure rules; do not
    # infer a local identity from the applicant's name or the host's directory.
    draft_query = (
        select(TourAllocation)
        .where(TourAllocation.event_id == event.id)
        .order_by(TourAllocation.id)
    )
    if lock:
        draft_query = draft_query.with_for_update().execution_options(populate_existing=True)
    drafts = db.exec(draft_query).all()
    if len(drafts) * len(dates) > 10_000:
        raise HTTPException(409, "The allocation plan changed. Preview again.")
    source_ids = select(TourAllocation.submission_id).where(TourAllocation.event_id == event.id)
    source_query = select(TourEoiSubmission).where(
        col(TourEoiSubmission.id).in_(source_ids), current_source_filter(config)
    )
    if lock:
        source_query = source_query.with_for_update().execution_options(populate_existing=True)
    sources = {s.id: s for s in db.exec(source_query)}
    contact_query = select(TourAllocationContact).where(
        col(TourAllocationContact.submission_id).in_(source_ids)
    )
    if lock:
        contact_query = contact_query.with_for_update().execution_options(populate_existing=True)
    contacts = {c.submission_id: c for c in db.exec(contact_query)}
    questions: dict[tuple[str, str | None, str], list[TourEoiQuestion]] = defaultdict(list)
    relevant = (
        select(TourEoiSubmission.id)
        .where(
            col(TourEoiSubmission.id).in_(source_ids),
            TourEoiSubmission.centre_id == TourEoiQuestion.centre_id,
            TourEoiSubmission.location_slug == TourEoiQuestion.location_slug,
            TourEoiSubmission.form_id == TourEoiQuestion.form_id,
        )
        .exists()
    )
    question_query = select(TourEoiQuestion).where(
        relevant,
        col(TourEoiQuestion.active).is_(True),
        TourEoiQuestion.question_type == "yes_no",
    )
    if lock:
        question_query = question_query.with_for_update().execution_options(populate_existing=True)
    for q in db.exec(question_query):
        questions[q.centre_id, q.location_slug, q.form_id].append(q)

    target_query = select(SevaDemand).where(SevaDemand.event_id == event.id)
    if lock:
        target_query = target_query.with_for_update().execution_options(populate_existing=True)
    targets = {t.id: t for t in db.exec(target_query)}
    if any(row.target_id not in targets for row in drafts):
        raise HTTPException(409, "An allocation target no longer belongs to this event.")
    work = plans.workspace(db, host, event.id, access=access)
    visible = {p.id: p for p in work.assignments}
    current = {p.submission_id: p for p in work.candidates}
    if set(visible) != {p.id for p in drafts}:
        raise HTTPException(409, "The allocation plan changed. Preview again.")
    target_error: dict[str, str] = {}
    depths = {}
    for t in targets.values():
        if t.deleted_at is not None:
            target_error[t.id] = "This allocation target was removed."
            continue
        try:
            leaf = seva_demand._require_assignable_leaf(db, t.seva_area_id)
            seva_demand._assert_event_area_compatible(event, leaf, db)
            depths[t.id] = leaf.depth
        except HTTPException:
            target_error[t.id] = "This area is no longer assignable for this event."

    saved: dict[tuple[str, date, str, str], TourEventSevaDay] = {}
    saved_by_submission: dict[tuple[str, date], list[TourEventSevaDay]] = defaultdict(list)
    occupied: dict[tuple[str, date], set[tuple[str, str]]] = defaultdict(set)
    ledger_query = select(TourEventSevaDay).where(
        TourEventSevaDay.event_id == event.id, col(TourEventSevaDay.service_date).in_(dates)
    )
    if lock:
        ledger_query = ledger_query.with_for_update().execution_options(populate_existing=True)
    for row in db.exec(ledger_query):
        saved_by_submission[row.submission_id, row.service_date].append(row)
        for kind, value in (
            ("submission", row.submission_id),
            ("person", row.sevadar_id),
            ("reference", row.verified_reference_hash),
        ):
            if value:
                saved[row.seva_area_id, row.service_date, kind, value] = row
        key = ("person", row.sevadar_id) if row.sevadar_id else ("eoi", row.submission_id)
        if not row.seva_id:
            occupied[row.seva_area_id, row.service_date].add(key)

    # Keep all covering roles, not just the first row. A matching assignment
    # must not hide another manual assignment with a conflicting role.
    existing: dict[tuple[str, str, date], dict[SevaRole, str]] = defaultdict(dict)
    live_links: set[tuple[str, str, str, date, SevaRole]] = set()
    seva_query = (
        select(Seva)
        .where(
            Seva.event_id == event.id,
            Seva.status == SevaStatus.ACTIVE,
            col(Seva.deleted_at).is_(None),
            (col(Seva.start_date).is_(None) | (col(Seva.start_date) <= dates[-1])),
            (col(Seva.end_date).is_(None) | (col(Seva.end_date) >= dates[0])),
        )
        .order_by(Seva.id)
    )
    if lock:
        seva_query = seva_query.with_for_update().execution_options(populate_existing=True)
    for seva in db.exec(seva_query):
        for d in dates:
            if (not seva.start_date or seva.start_date <= d) and (
                not seva.end_date or seva.end_date >= d
            ):
                existing[seva.sevadar_id, seva.seva_area_id, d].setdefault(seva.role, seva.id)
                live_links.add((seva.id, seva.sevadar_id, seva.seva_area_id, d, seva.role))
                occupied[seva.seva_area_id, d].add(("person", seva.sevadar_id))

    persons = {p.sevadar_id for p in work.assignments if p.eligible and p.sevadar_id}
    home: set[str] = set()
    active: set[str] = set()
    readable_profiles: set[str] = set()
    visiting: dict[str, list[SevadarOperationalPlacement]] = defaultdict(list)
    tz = centre_timezone(db, event.centre_id)
    now = utc_now()
    # General SIMS seva requires a home or currently active host placement. For
    # dated work also respect placement expiry on the selected day. Tour-only
    # and visiting EOIs remain real event assignments without changing membership.
    for chunk in _chunks(sorted(persons)):
        profile_query = (
            select(Sevadar.id, Sangat.centre_id)
            .join(Sangat, col(Sangat.id) == col(Sevadar.sangat_id))
            .join(Centre, col(Centre.id) == col(Sangat.centre_id))
            .where(
                col(Sevadar.id).in_(chunk),
                Sevadar.status == SevadarStatus.ACTIVE,
                Sangat.status == SangatStatus.ACTIVE,
                col(Centre.is_active).is_(True),
            )
        )
        if lock:
            profile_query = profile_query.with_for_update()
        for profile_id, centre_id in db.exec(profile_query):
            active.add(profile_id)
            if "sevadar.read" in access.permissions_for(centre_id):
                readable_profiles.add(profile_id)
            if centre_id == event.centre_id:
                home.add(profile_id)
        placements_query = select(SevadarOperationalPlacement).where(
            SevadarOperationalPlacement.centre_id == event.centre_id,
            col(SevadarOperationalPlacement.sevadar_id).in_(chunk),
            SevadarOperationalPlacement.status == PlacementStatus.ACTIVE.value,
            col(SevadarOperationalPlacement.valid_from) <= now,
            (
                col(SevadarOperationalPlacement.valid_to).is_(None)
                | (col(SevadarOperationalPlacement.valid_to) > now)
            ),
        )
        if lock:
            placements_query = placements_query.with_for_update().execution_options(
                populate_existing=True
            )
        for placement in db.exec(placements_query):
            visiting[placement.sevadar_id].append(placement)

    days: list[_Day] = []
    for draft in drafts:
        v = visible[draft.id]
        target = targets[draft.target_id]
        person = current.get(draft.submission_id)
        sid = person.sevadar_id if person and v.eligible else None
        s = sources.get(draft.submission_id)
        eligible = bool(
            v.eligible
            and person
            and s
            and plans._same_applicant(draft, s, contacts.get(s.id))
            and plans._current_source(s, person, host, contacts.get(s.id))
            and (not sid or sid in active)
            and s.location_slug == draft.source_location_slug
        )
        unavailable = (
            day_exclusions(s, questions[s.centre_id, s.location_slug, s.form_id], dates)
            if s and eligible
            else {}
        )
        fallback = f"EOI {draft.submission_id[-8:]}"
        source_label = (
            (s.guest_name if s.identity_mode == "guest" else s.initials) if s and eligible else None
        ) or fallback
        name = (
            v.display_name if eligible and (not sid or sid in readable_profiles) else source_label
        )
        intended_role = SevaRole(draft.role)
        for d in dates:
            entry = _Day(
                draft,
                name,
                source_label,
                v.target_label,
                target.seva_area_id,
                sid,
                d,
                target.required_count,
            )
            days.append(entry)
            entry.reason = (
                target_error.get(target.id)
                if eligible
                else "The original applicant is no longer eligible."
            ) or unavailable.get(d)
            if entry.reason:
                continue
            entry.ordinary = sid is not None and (
                sid in home
                or any(
                    placement.valid_from.astimezone(tz).date() <= d
                    and (placement.valid_to is None or placement.valid_to.astimezone(tz).date() > d)
                    for placement in visiting[sid]
                )
            )
            match = next(
                (
                    saved[entry.area, d, k, x]
                    for k, x in (
                        ("submission", draft.submission_id),
                        ("person", sid),
                        ("reference", draft.verified_reference_hash),
                    )
                    if x and (entry.area, d, k, x) in saved
                ),
                None,
            )
            covering = existing.get((sid, entry.area, d), {}) if sid else {}
            if match and match.role != intended_role:
                entry.reason = (
                    "The saved event role differs from this allocation; review the event roster."
                )
                continue
            if any(role != intended_role for role in covering):
                entry.reason = (
                    "A covering SIMS assignment has a different role; review it before applying."
                )
                continue
            if match:
                if match.seva_id and (
                    not sid or (match.seva_id, sid, entry.area, d, intended_role) not in live_links
                ):
                    entry.reason = "The linked SIMS assignment changed; review the event roster."
                elif match.identity_hash == draft.identity_hash and match.sevadar_id == sid:
                    entry.already = True
                else:
                    entry.reason = (
                        "An existing assignment has different identity evidence; review it."
                    )
            else:
                entry.existing_seva = covering.get(intended_role)
                if entry.ordinary and not entry.existing_seva and depths[target.id] != 2:
                    entry.reason = "Choose a depth-2 sub-area for an operational SIMS assignment."

    # Replacing another team requires one clear current destination. Keep
    # intentional multi-team allocations and never infer a different identity.
    planned_areas: dict[tuple[str, str], set[str]] = defaultdict(set)
    for draft in drafts:
        for kind, value in (
            ("submission", draft.submission_id),
            ("person", draft.sevadar_id),
            ("reference", draft.verified_reference_hash),
        ):
            if value:
                planned_areas[kind, value].add(targets[draft.target_id].seva_area_id)
    for x in days:
        if x.reason or not x.plan.identity_hash:
            continue
        areas = set(planned_areas["submission", x.plan.submission_id])
        if x.person:
            areas.update(planned_areas["person", x.person])
        if x.plan.verified_reference_hash:
            areas.update(planned_areas["reference", x.plan.verified_reference_hash])
        if areas == {x.area}:
            x.replaces = sorted(
                (
                    row
                    for row in saved_by_submission[x.plan.submission_id, x.day]
                    if row.seva_area_id != x.area
                    and row.identity_hash == x.plan.identity_hash
                    and row.source_location_slug == x.plan.source_location_slug
                    and row.sevadar_id == x.person
                ),
                key=lambda row: row.id,
            )

    owned = owned_publications(db, [old for x in days for old in x.replaces], lock=lock)
    _check_capacity(days, occupied, live_links, set(owned))

    # Include the precise roster rows to replace. A changed set requires a new
    # preview; an ordinary confirmation with no replacements remains retryable.
    signature = [
        (
            x.plan.id,
            x.plan.version,
            x.plan.role,
            x.plan.identity_hash,
            x.plan.source_location_slug,
            x.person,
            x.name,
            x.area,
            x.area_label,
            x.day.isoformat(),
            x.limit,
            x.ordinary,
            x.reason,
            [(row.id, row.seva_id, row.seva_area_id, row.area_label) for row in x.replaces],
        )
        for x in days
    ]
    token = hashlib.sha256(
        json.dumps(
            [
                host,
                event.id,
                str(event.start_date),
                str(event.end_date),
                [str(d) for d in dates],
                signature,
            ],
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    rows: dict[str, TourEventSevaPreviewRow] = {}
    for x in days:
        if x.plan.id not in rows:
            rows[x.plan.id] = TourEventSevaPreviewRow(
                allocation_id=x.plan.id,
                display_name=x.name,
                area_label=x.area_label,
                role=x.plan.role,
                ready_dates=[],
                already_assigned_dates=[],
                skipped_dates=[],
            )
        row = rows[x.plan.id]
        if x.reason:
            row.skipped_dates.append(TourEventSevaSkippedDate(date=x.day, reason=x.reason))
        elif x.already and not x.replaces:
            row.already_assigned_dates.append(x.day)
        else:
            row.ready_dates.append(x.day)
            row.replacements.extend(
                TourEventSevaReplacement(date=x.day, previous_area_label=old.area_label)
                for old in x.replaces
            )
    return (
        TourEventSevaPreview(
            preview_token=token,
            dates=dates,
            rows=list(rows.values()),
            ready_count=sum(len(r.ready_dates) for r in rows.values()),
            already_assigned_count=sum(len(r.already_assigned_dates) for r in rows.values()),
            skipped_count=sum(len(r.skipped_dates) for r in rows.values()),
        ),
        days,
        owned,
    )


def _check_capacity(
    days: list[_Day],
    occupied: dict[tuple[str, date], set[tuple[str, str]]],
    live_links: set[tuple[str, str, str, date, SevaRole]],
    owned: set[str],
) -> None:
    # Start with the proposed final roster, including reciprocal team moves.
    # A retained manual assignment still occupies its seat.
    load = Counter({slot: len(people) for slot, people in occupied.items()})
    coverage: dict[tuple[str, str, date], set[str]] = defaultdict(set)
    for seva_id, person, area, day, _ in live_links:
        coverage[person, area, day].add(seva_id)
    incoming: dict[tuple[str, date], list[_Day]] = defaultdict(list)
    departures: dict[tuple[str, date], list[tuple[str, date]]] = defaultdict(list)
    for entry in days:
        if entry.reason:
            continue
        target = (entry.area, entry.day)
        if not entry.already and not entry.existing_seva:
            incoming[target].append(entry)
            load[target] += 1
        for old in entry.replaces:
            covering = coverage.get((old.sevadar_id, old.seva_area_id, old.service_date), set())
            if (
                old.seva_id is None
                and not covering
                or (old.seva_id in owned and covering == {old.seva_id})
            ):
                source = (old.seva_area_id, old.service_date)
                load[source] -= 1
                departures[entry.plan.id, entry.day].append(source)

    # If a team cannot accept every incoming person, keep their previous seats
    # occupied. Propagate that change to any other move relying on those seats.
    queue = deque(incoming)
    while queue:
        target = queue.popleft()
        arrivals = incoming.get(target)
        if not arrivals or load[target] <= arrivals[0].limit:
            continue
        del incoming[target]
        for entry in arrivals:
            entry.reason = "There are not enough places left in this area on this date."
            entry.replaces.clear()
            for source in departures[entry.plan.id, entry.day]:
                load[source] += 1
                queue.append(source)


def _chunks(ids: list[str]):
    for i in range(0, len(ids), 500):
        yield ids[i : i + 500]


def preview(
    db: Session, host: Destination, event_id: str, dates: list[date], access: EffectiveAccess
) -> TourEventSevaPreview:
    config = effective_settings(db)
    event = plans._event(
        plans._events(db, plans._require_host(db, host, config, access), event_id=event_id),
        event_id,
    )
    if plans._archived(event, centre_today(db, event.centre_id)):
        raise HTTPException(409, "This Master Tour event is archived.")
    return _build(db, host, event, dates, access, config, lock=False)[0]


def confirm(
    db: Session,
    host: Destination,
    event_id: str,
    dates: list[date],
    preview_token: str,
    access: EffectiveAccess,
    actor_id: str,
    *,
    confirm_replacements: bool = False,
) -> TourEventSevaResult:
    with plans.mutation(db, host, event_id, access) as (event, config):
        state, days, owned = _build(db, host, event, dates, access, config, lock=True)
        if not hmac.compare_digest(state.preview_token, preview_token):
            raise HTTPException(
                409, "The event or its allocations changed. Preview again before applying."
            )
        replaced = [old for x in days for old in x.replaces]
        if replaced and not confirm_replacements:
            raise HTTPException(409, "Review and confirm the published team changes before saving.")
        retire_published_days(db, event, actor_id, replaced, owned)
        created_count = 0
        new_assignment: Seva | None = None
        new_assignment_plan: str | None = None
        for x in days:
            if x.reason or x.already:
                continue
            created_count += 1
            seva_id = x.existing_seva
            if not seva_id and x.ordinary and x.person:
                # _build orders days within each allocation. Keep the daily
                # roster links, but group adjacent days on the new Seva record.
                if (
                    new_assignment is not None
                    and new_assignment_plan == x.plan.id
                    and new_assignment.end_date is not None
                    and (x.day - new_assignment.end_date).days == 1
                ):
                    new_assignment.end_date = x.day
                else:
                    new_assignment = Seva(
                        sevadar_id=x.person,
                        event_id=event.id,
                        seva_area_id=x.area,
                        role=SevaRole(x.plan.role),
                        start_date=x.day,
                        end_date=x.day,
                        created_by=actor_id,
                        updated_by=actor_id,
                    )
                    new_assignment_plan = x.plan.id
                    db.add(new_assignment)
                    # The day roster has an FK, but no ORM relationship to the
                    # normal assignment; ensure its insert precedes the link.
                    db.flush([new_assignment])
                    audit_service.record_registered(
                        db,
                        action="seva.create",
                        entity_type="seva",
                        entity_id=new_assignment.id,
                        actor_id=actor_id,
                        centre_id=event.centre_id,
                        field="seva_area_id",
                        new_value=x.area,
                        reason=PUBLICATION_REASON,
                    )
                seva_id = new_assignment.id
            assert x.plan.source_location_slug
            db.add(
                TourEventSevaDay(
                    allocation_id=x.plan.id,
                    submission_id=x.plan.submission_id,
                    source_location_slug=x.plan.source_location_slug,
                    display_name=x.roster_label,
                    area_label=x.area_label,
                    event_id=event.id,
                    seva_area_id=x.area,
                    service_date=x.day,
                    role=SevaRole(x.plan.role),
                    sevadar_id=x.person,
                    seva_id=seva_id,
                    identity_hash=x.plan.identity_hash,
                    verified_reference_hash=x.plan.verified_reference_hash,
                    created_by=actor_id,
                    updated_by=actor_id,
                )
            )
        if created_count:
            audit_service.record_registered(
                db,
                action="tour_allocation.apply",
                entity_type="event",
                entity_id=event.id,
                actor_id=actor_id,
                centre_id=event.centre_id,
                field="event_seva_days",
                new_value=created_count,
            )
        if replaced:
            audit_service.record_registered(
                db,
                action="tour_allocation.apply",
                entity_type="event",
                entity_id=event.id,
                actor_id=actor_id,
                centre_id=event.centre_id,
                field="event_seva_replaced_days",
                new_value=len(replaced),
            )
        return TourEventSevaResult(
            created_count=created_count,
            already_assigned_count=state.already_assigned_count,
            skipped_count=state.skipped_count,
            replaced_count=len(replaced),
        )
