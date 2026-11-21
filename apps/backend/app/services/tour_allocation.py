"""Manual, event-scoped allocation plans over the live Tour EOI mirror.

Planning never writes operational Seva. A plan survives source withdrawal, is
flagged for review, and cannot be edited until the original EOI qualifies again.
"""

import re
from collections import Counter
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import date
from typing import cast

from fastapi import HTTPException
from sqlalchemy import select as sa_select
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlmodel import Session, col, select

from app.core.config import settings
from app.core.time import centre_today, utc_now
from app.models.centre import Centre
from app.models.sangat import Sangat
from app.models.seva_area import MASTER_TOUR_EVENT_TYPE_CODE, Event, EventType
from app.models.seva_demand import SevaDemand
from app.models.sevadar import Sevadar
from app.models.tour_allocation import (
    Kind,
    TourAllocation,
    TourAllocationCandidate,
    TourAllocationEvent,
    TourAllocationRead,
    TourAllocationTarget,
    TourAllocationWorkspace,
)
from app.services import audit_service, seva_demand
from app.services.tour_allocation_candidates import (
    Destination,
    candidates,
    host_centre,
    source_destination,
)


def _events(
    db: Session, destination: Destination, *, event_id: str | None = None, lock: bool = False
) -> Sequence[Event]:
    host = host_centre(db, destination)
    if host is None:
        return []
    query = (
        select(Event)
        .join(EventType, col(EventType.id) == col(Event.event_type_id))
        .where(
            Event.centre_id == host.id,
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


def workspace(
    db: Session, destination: Destination, event_id: str | None
) -> TourAllocationWorkspace:
    events = _events(db, destination)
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
        events = [e for e in events if e.id not in archived or e.id in with_history]
    live = [e for e in events if e.id not in archived]
    if event_id is not None:
        _event(events, event_id)
    elif len(live) == 1:
        event_id = live[0].id
    people = [
        TourAllocationCandidate.model_validate(person) for person in candidates(db, destination)
    ]
    result = TourAllocationWorkspace(
        configured_sources=[
            s for s, _ in settings.tour_eoi_location_centres if source_destination(s) == destination
        ],
        guest_feed_enabled=settings.TOUR_EOI_INCLUDE_GUESTS,
        events=[
            TourAllocationEvent(id=e.id, name=e.name, archived=e.id in archived) for e in events
        ],
        event_id=event_id,
        candidates=[] if event_id in archived else people,
        targets=[],
        assignments=[],
    )
    if event_id is None:
        return result
    planned = db.execute(
        sa_select(
            TourAllocation,
            col(Centre.name),
            col(Sangat.first_name),
            col(Sangat.last_name),
            col(Sangat.centre_id),
        )
        .join(Centre, col(Centre.id) == col(TourAllocation.source_centre_id))
        .join(Sevadar, col(Sevadar.id) == col(TourAllocation.sevadar_id))
        .join(Sangat, col(Sangat.id) == col(Sevadar.sangat_id))
        .where(TourAllocation.event_id == event_id)
        .order_by(TourAllocation.created_at, TourAllocation.id)
    ).all()
    counts = Counter(row[0].target_id for row in planned)
    demand = db.exec(select(SevaDemand).where(SevaDemand.event_id == event_id)).all()
    area_cache = seva_demand._load_area_cache(db, {d.seva_area_id for d in demand})
    labels = {}
    for d in demand:
        path = seva_demand.to_read(db, d, "", area_cache)
        parts = [path.category_name, path.area_name]
        if path.sub_area_id != path.area_id:
            parts.append(path.sub_area_name)
        label = " / ".join(p for p in parts if p)
        labels[d.id] = label
        if d.deleted_at is None:
            result.targets.append(
                TourAllocationTarget(
                    id=d.id,
                    label=label,
                    required_count=d.required_count,
                    assigned_count=counts[d.id],
                )
            )
    result.targets.sort(key=lambda t: (t.label.casefold(), t.id))
    pool = {p.sevadar_id: p for p in people}
    for plan, centre_name, first, last, home_id in planned:
        person = pool.get(plan.sevadar_id)
        # Preserve a useful history without displaying current identity details
        # for someone who subsequently moved away from the recorded centre.
        fallback = f"Former candidate ({plan.sevadar_id[-8:]})"
        if home_id == plan.source_centre_id:
            fallback = " ".join(part for part in (first, last) if part) or fallback
        result.assignments.append(
            TourAllocationRead(
                id=plan.id,
                sevadar_id=plan.sevadar_id,
                display_name=person.display_name if person else fallback,
                source_centre_name=centre_name,
                eligible=bool(person and person.submission_id == plan.submission_id),
                target_id=plan.target_id,
                target_label=labels[plan.target_id],
                kind=cast(Kind, plan.kind),
                notes=plan.notes,
                version=plan.version,
            )
        )
    return result


@contextmanager
def mutation(db: Session, destination: Destination, event_id: str) -> Iterator[Event]:
    """Serialize planners on an event, including SQLite which ignores FOR UPDATE."""
    try:
        if db.get_bind().dialect.name == "sqlite":
            # Reserve the writer before any read/validate/write sequence.
            db.execute(
                update(TourAllocation)
                .where(TourAllocation.id == "")
                .values(version=TourAllocation.version)
            )
        event = _event(_events(db, destination, event_id=event_id, lock=True), event_id)
        if _archived(event, centre_today(db, event.centre_id)):
            raise HTTPException(409, "This Master Tour event is archived; its plan is read-only.")
        yield event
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
) -> None:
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


def add(
    db: Session,
    destination: Destination,
    event: Event,
    ids: list[str],
    target_id: str,
    kind: Kind,
    notes: str,
    actor_id: str,
) -> None:
    if len(set(ids)) != len(ids):
        raise HTTPException(422, "Select each sevadar only once.")
    _capacity(db, event, target_id, needed=len(ids))
    pool = {
        p.sevadar_id: p
        for p in candidates(db, destination, sevadar_id=ids[0] if len(ids) == 1 else None)
    }
    for identifier in ids:
        person = pool.get(identifier)
        if not person:
            raise HTTPException(409, "A selected sevadar has no eligible EOI for this destination.")
        plan = TourAllocation(
            event_id=event.id,
            target_id=target_id,
            kind=kind,
            notes=notes,
            sevadar_id=person.sevadar_id,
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
    kind: Kind,
    notes: str,
    actor_id: str,
) -> None:
    plan = _assignment(db, event, plan_id, version)
    people = candidates(db, destination, sevadar_id=plan.sevadar_id)
    if not any(p.submission_id == plan.submission_id for p in people):
        raise HTTPException(409, "This assignment's original EOI is no longer eligible.")
    _capacity(db, event, target_id, needed=1, exclude=plan.id)
    previous = plan.target_id
    plan.target_id, plan.kind, plan.notes = target_id, kind, notes
    plan.updated_by, plan.updated_at, plan.version = actor_id, utc_now(), version + 1
    db.add(plan)
    audit_service.record_registered(
        db,
        action="tour_allocation.update",
        entity_type="tour_eoi_allocation",
        entity_id=plan.id,
        actor_id=actor_id,
        centre_id=event.centre_id,
        field="target_id",
        old_value=previous,
        new_value=target_id,
        subject_version=plan.version,
    )


def remove(db: Session, event: Event, plan_id: str, version: int, actor_id: str) -> None:
    plan = _assignment(db, event, plan_id, version)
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
