"""Allocation-gap report read model (Decision 029 / Plan 25 Package 2).

Compares active ``seva_demand`` required counts to distinct ACTIVE ``seva``
assignments. Read-only — never mutates demand or seva.
"""

from __future__ import annotations

from sqlalchemy import and_, func, or_
from sqlalchemy.orm import aliased
from sqlmodel import Session, SQLModel, select

from app.models.seva import Seva, SevaStatus
from app.models.seva_area import Event, SevaArea
from app.models.seva_demand import SevaDemand


class AllocationReportRow(SQLModel):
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


def _allocated_by_event_area(db: Session, *, event_ids: set[str]) -> dict[tuple[str, str], int]:
    if not event_ids:
        return {}
    rows = db.exec(
        select(Seva.event_id, Seva.seva_area_id, func.count(func.distinct(Seva.sevadar_id)))
        .where(
            Seva.event_id.in_(event_ids),
            Seva.status == SevaStatus.ACTIVE,
            Seva.deleted_at.is_(None),
        )
        .group_by(Seva.event_id, Seva.seva_area_id)
    ).all()
    return {(event_id, area_id): int(count) for event_id, area_id, count in rows}


def build_allocation_report(
    db: Session,
    *,
    allowed_centres: set[str] | None,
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
        select(SevaDemand, Event)
        .join(Event, Event.id == SevaDemand.event_id)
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
    event_ids = {event.id for _demand, event in demand_rows}
    allocated_map = _allocated_by_event_area(db, event_ids=event_ids)

    rows: list[AllocationReportRow] = []
    for demand, event in demand_rows:
        try:
            cat_id, cat_name, ar_id, ar_name, leaf = _area_ancestors(db, demand.seva_area_id)
        except ValueError:
            raise RuntimeError(
                f"Allocation demand {demand.id} references missing seva area "
                f"{demand.seva_area_id}"
            )
        if category_id is not None and cat_id != category_id:
            continue
        if area_id is not None and ar_id != area_id:
            continue
        if sub_area_id is not None and leaf.id != sub_area_id:
            continue
        allocated = allocated_map.get((demand.event_id, demand.seva_area_id), 0)
        variance, status_label = variance_status(allocated, demand.required_count)
        rows.append(
            AllocationReportRow(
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
