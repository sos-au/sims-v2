"""Read-only, permission-scoped people behind a single allocation report row."""

from __future__ import annotations

from typing import Literal

from fastapi import HTTPException
from sqlalchemy import String, and_, func, type_coerce
from sqlalchemy import select as sa_select
from sqlmodel import Session, SQLModel, col, select

from app.models.centre import Centre
from app.models.sangat import Sangat
from app.models.seva import Seva, SevaStatus
from app.models.seva_area import Event, EventType
from app.models.seva_demand import SevaDemand
from app.models.sevadar import Sevadar
from app.models.tour_allocation import TourEventSevaDay
from app.services import tour_allocation as plans
from app.services.allocation_report import (
    _placements_by_demand,
    can_view_people,
    counts_tour_plan,
    operational_people,
)
from app.services.auth import EffectiveAccess
from app.services.tour_allocation_candidates import Destination, host_centre
from app.services.tour_eoi_settings import effective_settings


class AllocationPlanRemoval(SQLModel):
    host: Destination
    assignment_id: str
    version: int


class AllocationDemandPerson(SQLModel):
    display_name: str
    centre_name: str | None
    role: str | None
    removal: AllocationPlanRemoval | None = None


class AllocationDemandPeople(SQLModel):
    allocation_source: Literal["tour_planner", "operational_seva"]
    people: list[AllocationDemandPerson]
    restricted_count: int


def _host(db: Session, centre_id: str) -> Destination | None:
    config = effective_settings(db)
    hosts: tuple[Destination, ...] = ("melbourne", "sydney", "perth")
    matches = [
        host
        for host in hosts
        if (centre := host_centre(db, host, config)) is not None and centre.id == centre_id
    ]
    return matches[0] if len(matches) == 1 else None


def _planned(db: Session, demand: SevaDemand, event: Event, access: EffectiveAccess):
    total = _placements_by_demand(db, {demand.id}).get(demand.id, 0)
    if not total:
        return [], 0
    host = _host(db, event.centre_id)
    if host is None:
        return [], total
    # Use the planner's guarded identities; do not join mutable EOIs to a
    # saved placement by legacy ID or name, or expose contact data.
    workspace = plans.workspace(db, host, event.id, access=access)
    editable = any(e.id == event.id and not e.archived for e in workspace.events)
    members = [placement for placement in workspace.assignments if placement.target_id == demand.id]
    people = [
        AllocationDemandPerson(
            display_name=p.display_name,
            centre_name=p.source_centre_name,
            role=p.role.value,
            removal=AllocationPlanRemoval(host=host, assignment_id=p.id, version=p.version)
            if editable
            else None,
        )
        for p in members
        if p.eligible
    ]
    return people, len(members) - len(people)


def _operational(db: Session, demand: SevaDemand, event: Event, access: EffectiveAccess):
    counted = operational_people({event.id}, demand.seva_area_id)
    # Restrict the profile join itself to readable homes. A report grant at
    # the event's centre never grants names or roles from a different home.
    role = type_coerce(Seva.role, String)
    home_join = col(Sangat.id) == col(Sevadar.sangat_id)
    if "sevadar.read" not in access.national_permissions or not access.is_national:
        homes = [cid for cid in access.centre_ids if "sevadar.read" in access.permissions_for(cid)]
        home_join = and_(home_join, col(Sangat.centre_id).in_(homes))
    stmt = (
        sa_select(
            counted.c.kind,
            counted.c.identity,
            col(Sangat.first_name),
            col(Sangat.last_name),
            col(Centre.name),
            func.min(role),
            func.max(role),
        )
        .select_from(counted)
        .outerjoin(Sevadar, and_(counted.c.kind == "person", counted.c.identity == col(Sevadar.id)))
        .outerjoin(Sangat, home_join)
        .outerjoin(Centre, col(Centre.id) == col(Sangat.centre_id))
        .outerjoin(
            Seva,
            and_(
                col(Sangat.id).is_not(None),
                col(Seva.sevadar_id) == col(Sevadar.id),
                col(Seva.seva_area_id) == demand.seva_area_id,
                col(Seva.event_id) == event.id,
                Seva.status == SevaStatus.ACTIVE,
                col(Seva.deleted_at).is_(None),
            ),
        )
        .group_by(
            counted.c.kind, counted.c.identity, Sangat.first_name, Sangat.last_name, Centre.name
        )
    )
    rows = db.execute(stmt).all()
    people = [
        AllocationDemandPerson(
            display_name=name, centre_name=centre, role=low if low == high else None
        )
        for _, _, first, last, centre, low, high in rows
        if (name := " ".join(part for part in (first, last) if part).strip())
    ]
    if (
        len(rows) > len(people)
        and access.can_plan_tour_for(event.centre_id)
        and (host := _host(db, event.centre_id)) is not None
    ):
        # A published visitor has no SIMS home. Only their host's planner can
        # read the frozen public name, never the feed or a guessed profile.
        guests = {(row.kind, row.identity) for row in rows if row.kind != "person"}
        if guests:
            try:
                plans.readable_event(db, host, event.id, access)
            except HTTPException as exc:
                if exc.status_code not in (403, 404):
                    raise
                return people, len(rows) - len(people)
            day = TourEventSevaDay
            snapshots = db.exec(
                select(day)
                .where(
                    day.event_id == event.id,
                    day.seva_area_id == demand.seva_area_id,
                    col(day.sevadar_id).is_(None),
                    col(day.seva_id).is_(None),
                )
                .order_by(col(day.service_date).desc(), col(day.id).desc())
            )
            for snapshot in snapshots:
                key = (
                    ("reference", snapshot.verified_reference_hash)
                    if snapshot.verified_reference_hash
                    else ("submission", snapshot.submission_id)
                )
                if key in guests and snapshot.display_name.strip():
                    guests.remove(key)
                    people.append(
                        AllocationDemandPerson(
                            display_name=snapshot.display_name,
                            centre_name=snapshot.source_location_slug.replace("-", " ").title()
                            or None,
                            role=snapshot.role.value,
                        )
                    )
    return people, len(rows) - len(people)


def demand_people(
    db: Session, demand_id: str, access: EffectiveAccess, allowed: list[str] | None
) -> AllocationDemandPeople:
    stmt = (
        select(SevaDemand, Event, EventType.code)
        .join(Event, col(Event.id) == col(SevaDemand.event_id))
        .outerjoin(EventType, col(EventType.id) == col(Event.event_type_id))
        .where(SevaDemand.id == demand_id, col(SevaDemand.deleted_at).is_(None))
    )
    if allowed is not None:
        stmt = stmt.where(col(Event.centre_id).in_(allowed))
    row = db.exec(stmt).one_or_none()
    if not row:
        raise HTTPException(404, "Allocation demand not found.")
    demand, event, event_type = row
    planned = counts_tour_plan(access, event.centre_id, event_type, "reports.allocation.read")
    if not can_view_people(access, event.centre_id, planned):
        raise HTTPException(403, "You do not have access to the people behind this count.")
    people, restricted = (_planned if planned else _operational)(db, demand, event, access)
    people.sort(key=lambda p: (p.display_name.casefold(), p.centre_name or "", p.role or ""))
    return AllocationDemandPeople(
        allocation_source="tour_planner" if planned else "operational_seva",
        people=people,
        restricted_count=restricted,
    )
