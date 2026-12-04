"""Allocation-gap report read model (Decision 029 / Plan 25 Package 2).

Compares live demand with operational seva or, for authorized Master Tour
planners, saved EOI placements. This report never promotes a draft to live seva.
"""

from __future__ import annotations

from typing import Any, Literal

from sqlalchemy import Select, and_, case, func, literal, or_, union
from sqlalchemy import select as sa_select
from sqlalchemy.orm import aliased
from sqlmodel import Session, SQLModel, col, select

from app.models.seva import Seva, SevaStatus
from app.models.seva_area import MASTER_TOUR_EVENT_TYPE_CODE, Event, EventType, SevaArea
from app.models.seva_demand import SevaDemand
from app.models.tour_allocation import TourAllocation, TourEventSevaDay
from app.services.auth import EffectiveAccess


class AllocationReportRow(SQLModel):
    demand_id: str | None = None
    event_id: str
    event_name: str
    centre_id: str
    seva_area_id: str
    seva_area_name: str
    category_id: str | None = None
    category_name: str | None = None
    area_id: str | None = None
    area_name: str | None = None
    sub_area_id: str | None = None
    sub_area_name: str | None = None
    required_count: int
    allocated: int
    allocation_source: Literal["operational_seva", "tour_planner"] = "operational_seva"
    can_view_people: bool = False
    variance: int
    status: str


class AllocationReportSummary(SQLModel):
    required_count: int
    allocated: int
    variance: int
    status: str
    row_count: int


class AllocationReportResponse(SQLModel):
    rows: list[AllocationReportRow]
    summary: AllocationReportSummary


def variance_status(allocated: int, required_count: int) -> tuple[int, str]:
    """Return (variance, Met|Over (+n)|Short (n))."""
    variance = allocated - required_count
    if variance == 0:
        return variance, "Met"
    if variance > 0:
        return variance, f"Over (+{variance})"
    return variance, f"Short ({abs(variance)})"


def _area_ancestors(
    db: Session, leaf_id: str
) -> tuple[str | None, str | None, str | None, str | None, SevaArea]:
    """Return (category_id, category_name, area_id, area_name, leaf) walking parent_id."""
    leaf = db.get(SevaArea, leaf_id)
    if leaf is None:
        raise ValueError(f"missing seva_area {leaf_id}")
    category_id: str | None = None
    category_name: str | None = None
    area_id: str | None = None
    area_name: str | None = None
    node: SevaArea | None = leaf
    seen: set[str] = set()
    while node is not None:
        if node.id in seen:
            raise ValueError(f"cycle in seva_area hierarchy at {node.id}")
        seen.add(node.id)
        if node.depth == 0:
            category_id = node.id
            category_name = node.name
        elif node.depth == 1:
            area_id = node.id
            area_name = node.name
        if node.parent_id is None:
            break
        node = db.get(SevaArea, node.parent_id)
        if node is None:
            raise ValueError(f"missing parent for seva_area {leaf_id}")
    return category_id, category_name, area_id, area_name, leaf


def operational_people(event_ids: set[str], area_id: str | None = None):
    """Distinct identities counted by both the aggregate and its people view."""
    regular: Select[Any] = sa_select(
        col(Seva.event_id),
        col(Seva.seva_area_id),
        literal("person").label("kind"),
        col(Seva.sevadar_id).label("identity"),
    ).where(
        col(Seva.event_id).in_(event_ids),
        Seva.status == SevaStatus.ACTIVE,
        col(Seva.deleted_at).is_(None),
    )
    day = TourEventSevaDay
    # A previously unlinked visitor may acquire an explicit SIMS match between
    # two dates. Use only the saved identities, never names or the mutable feed.
    known = aliased(day)
    represented_by_live_seva = (
        sa_select(1)
        .where(
            col(Seva.event_id) == col(known.event_id),
            col(Seva.seva_area_id) == col(known.seva_area_id),
            col(Seva.sevadar_id) == col(known.sevadar_id),
            Seva.status == SevaStatus.ACTIVE,
            col(Seva.deleted_at).is_(None),
        )
        .correlate(known)
        .exists()
    )
    also_published_with_profile = (
        sa_select(1)
        .where(
            known.event_id == day.event_id,
            known.seva_area_id == day.seva_area_id,
            col(known.sevadar_id).is_not(None),
            or_(col(known.seva_id).is_(None), represented_by_live_seva),
            or_(
                known.submission_id == day.submission_id,
                known.verified_reference_hash == day.verified_reference_hash,
            ),
        )
        .correlate(day)
        .exists()
    )
    event_only = sa_select(
        col(day.event_id),
        col(day.seva_area_id),
        case(
            (col(day.sevadar_id).is_not(None), "person"),
            (col(day.verified_reference_hash).is_not(None), "reference"),
            else_="submission",
        ),
        func.coalesce(
            col(day.sevadar_id), col(day.verified_reference_hash), col(day.submission_id)
        ),
    ).where(
        col(day.event_id).in_(event_ids),
        col(day.seva_id).is_(None),  # a linked Seva is already counted when active
        or_(col(day.sevadar_id).is_not(None), ~also_published_with_profile),
    )
    if area_id is not None:
        regular = regular.where(Seva.seva_area_id == area_id)
        event_only = event_only.where(day.seva_area_id == area_id)
    return union(regular, event_only).subquery()


def _allocated_by_event_area(db: Session, *, event_ids: set[str]) -> dict[tuple[str, str], int]:
    if not event_ids:
        return {}
    people = operational_people(event_ids)
    rows = db.execute(
        sa_select(people.c.event_id, people.c.seva_area_id, func.count())
        .select_from(people)
        .group_by(people.c.event_id, people.c.seva_area_id)
    ).all()
    return {(event_id, area_id): int(count) for event_id, area_id, count in rows}


def _placements_by_demand(db: Session, target_ids: set[str]) -> dict[str, int]:
    """Count placements, including guests. Retired targets cannot transfer their placements."""
    if not target_ids:
        return {}
    rows = db.exec(
        select(TourAllocation.target_id, func.count())
        .join(
            SevaDemand,
            and_(
                col(SevaDemand.id) == col(TourAllocation.target_id),
                col(SevaDemand.event_id) == col(TourAllocation.event_id),
            ),
        )
        .where(col(SevaDemand.id).in_(target_ids), col(SevaDemand.deleted_at).is_(None))
        .group_by(TourAllocation.target_id)
    ).all()
    return {target_id: count for target_id, count in rows}


def counts_tour_plan(
    access: EffectiveAccess | None, centre_id: str, event_type: str | None, permission: str
) -> bool:
    return bool(
        access
        and access.can_plan_tours_nationally
        and event_type == MASTER_TOUR_EVENT_TYPE_CODE
        and permission in access.permissions_for(centre_id)
    )


def can_view_people(access: EffectiveAccess | None, centre_id: str, planned: bool) -> bool:
    return bool(
        access
        and access.can_access_centre(centre_id)
        and "reports.allocation.read" in access.permissions_for(centre_id)
        and (planned or "sevadar.read" in access.permissions_for(centre_id))
    )


def build_allocation_report(
    db: Session,
    *,
    allowed_centres: set[str] | None,
    access: EffectiveAccess | None = None,
    report_permission: Literal[
        "reports.allocation.read", "reports.allocation.export"
    ] = "reports.allocation.read",
    event_id: str | None = None,
    category_id: str | None = None,
    area_id: str | None = None,
    sub_area_id: str | None = None,
    limit: int = 1000,
) -> AllocationReportResponse:
    """Build filtered rows then summary (filters apply before totals)."""
    leaf = aliased(SevaArea)
    parent = aliased(SevaArea)
    stmt = (
        select(SevaDemand, Event, EventType.code)
        .join(Event, Event.id == SevaDemand.event_id)
        .outerjoin(EventType, EventType.id == Event.event_type_id)
        .join(leaf, leaf.id == SevaDemand.seva_area_id)
        .where(SevaDemand.deleted_at.is_(None))
    )
    if event_id is not None:
        stmt = stmt.where(SevaDemand.event_id == event_id)
    if allowed_centres is not None:
        if not allowed_centres:
            empty = variance_status(0, 0)
            return AllocationReportResponse(
                rows=[],
                summary=AllocationReportSummary(
                    required_count=0,
                    allocated=0,
                    variance=empty[0],
                    status=empty[1],
                    row_count=0,
                ),
            )
        stmt = stmt.where(Event.centre_id.in_(allowed_centres))
    if sub_area_id is not None:
        stmt = stmt.where(leaf.id == sub_area_id)
    if area_id is not None:
        stmt = stmt.where(
            or_(
                leaf.id == area_id,
                and_(leaf.depth == 2, leaf.parent_id == area_id),
            )
        )
    if category_id is not None:
        stmt = stmt.outerjoin(parent, parent.id == leaf.parent_id).where(
            or_(
                and_(leaf.depth == 1, leaf.parent_id == category_id),
                and_(leaf.depth == 2, parent.parent_id == category_id),
            )
        )

    demand_rows = db.exec(stmt.limit(limit + 1)).all()
    if len(demand_rows) > limit:
        raise ValueError(f"Allocation report exceeds {limit} rows; narrow filters")
    # Centre scope alone is not authority for drafts (including unrestricted
    # centre scope). Host-scoped coordinators see drafts in their tour workspace,
    # not in this general report or its CSV. Calls with no principal stay operational.
    tour_targets = {
        demand.id
        for demand, event, event_type in demand_rows
        if counts_tour_plan(access, event.centre_id, event_type, report_permission)
    }
    allocated_map = _allocated_by_event_area(
        db,
        event_ids={event.id for demand, event, _ in demand_rows if demand.id not in tour_targets},
    )
    planned_map = _placements_by_demand(db, tour_targets)

    rows: list[AllocationReportRow] = []
    for demand, event, _ in demand_rows:
        try:
            cat_id, cat_name, ar_id, ar_name, leaf = _area_ancestors(db, demand.seva_area_id)
        except ValueError:
            raise RuntimeError(
                f"Allocation demand {demand.id} references missing seva area {demand.seva_area_id}"
            )
        if category_id is not None and cat_id != category_id:
            continue
        if area_id is not None and ar_id != area_id:
            continue
        if sub_area_id is not None and leaf.id != sub_area_id:
            continue
        from_planner = demand.id in tour_targets
        allocated = (
            planned_map.get(demand.id, 0)
            if from_planner
            else allocated_map.get((demand.event_id, demand.seva_area_id), 0)
        )
        variance, status_label = variance_status(allocated, demand.required_count)
        rows.append(
            AllocationReportRow(
                demand_id=demand.id,
                event_id=event.id,
                event_name=event.name,
                centre_id=event.centre_id,
                seva_area_id=leaf.id,
                seva_area_name=leaf.name,
                category_id=cat_id,
                category_name=cat_name,
                area_id=ar_id,
                area_name=ar_name,
                sub_area_id=leaf.id,
                sub_area_name=leaf.name,
                required_count=demand.required_count,
                allocated=allocated,
                allocation_source="tour_planner" if from_planner else "operational_seva",
                can_view_people=can_view_people(access, event.centre_id, from_planner),
                variance=variance,
                status=status_label,
            )
        )

    rows.sort(
        key=lambda r: (
            r.event_name,
            r.category_name or "",
            r.area_name or "",
            r.seva_area_name,
            r.seva_area_id,
        )
    )
    total_required = sum(r.required_count for r in rows)
    total_allocated = sum(r.allocated for r in rows)
    variance, status_label = variance_status(total_allocated, total_required)
    return AllocationReportResponse(
        rows=rows,
        summary=AllocationReportSummary(
            required_count=total_required,
            allocated=total_allocated,
            variance=variance,
            status=status_label,
            row_count=len(rows),
        ),
    )
