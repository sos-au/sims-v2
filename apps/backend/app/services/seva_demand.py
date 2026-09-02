"""Seva demand CRUD — planned headcount per event + leaf area (Decision 029)."""

from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.core.time import utc_now
from app.models.seva_area import Event, SevaArea
from app.models.seva_demand import SevaDemand, SevaDemandCreate, SevaDemandRead, SevaDemandUpdate
from app.services import audit_service
from app.services.catalogue_scope import resolve_catalogue_centre
from app.services.seva_service import EXCLUDED_AREA_NAMES

# Legacy ATTE family codes (e.g. REGS.ADMTN.ATTE) excluded alongside name match.
_EXCLUDED_AREA_CODE_MARKERS = ("ATTE",)


def _is_excluded_area(area: SevaArea) -> bool:
    if area.name in EXCLUDED_AREA_NAMES:
        return True
    code = (area.code or "").upper()
    return any(marker in code for marker in _EXCLUDED_AREA_CODE_MARKERS)


def _has_active_children(db: Session, area_id: str) -> bool:
    child = db.exec(
        select(SevaArea.id).where(
            SevaArea.parent_id == area_id,
            SevaArea.is_active == True,  # noqa: E712
        )
    ).first()
    return child is not None


def _require_assignable_leaf(db: Session, seva_area_id: str) -> SevaArea:
    """Accept the same assignable nodes ``seva`` uses: depth-2, or terminal depth-1."""
    leaf = db.get(SevaArea, seva_area_id)
    if leaf is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="seva_area_id not found.",
        )
    if not leaf.is_active:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="seva_area_id is inactive.",
        )
    if _is_excluded_area(leaf):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Attendance Register / ATTE areas cannot have seva demand.",
        )
    node = leaf
    seen: set[str] = set()
    while node.parent_id is not None:
        if node.id in seen:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="seva area hierarchy contains a cycle.",
            )
        seen.add(node.id)
        parent = db.get(SevaArea, node.parent_id)
        if parent is None or not parent.is_active:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="all seva area ancestors must be active.",
            )
        if parent.event_type_id != leaf.event_type_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="seva area ancestors must share the event type.",
            )
        node = parent
    # depth-2 sub-area, or depth-1 area with no children (two-level taxonomy).
    if leaf.depth == 2:
        return leaf
    if leaf.depth == 1 and not _has_active_children(db, leaf.id):
        return leaf
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        detail="seva_area_id must be an assignable leaf (sub-area or terminal area).",
    )


def require_event(db: Session, event_id: str, *, check_active: bool = True) -> Event:
    event = db.get(Event, event_id)
    if event is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="event_id not found.",
        )
    if check_active:
        _assert_active_event(event)
    return event


def _assert_active_event(event: Event) -> None:
    if not event.is_active:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="event_id is inactive.",
        )


def _assert_event_area_compatible(event: Event, leaf: SevaArea, db: Session) -> None:
    if event.event_type_id != leaf.event_type_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Event and seva area must share a compatible event type.",
        )
    if leaf.parent_centre_id != resolve_catalogue_centre(db, event.centre_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Seva area belongs to a different centre catalogue.",
        )


def _find_active_demand(db: Session, *, event_id: str, seva_area_id: str) -> SevaDemand | None:
    return db.exec(
        select(SevaDemand).where(
            SevaDemand.event_id == event_id,
            SevaDemand.seva_area_id == seva_area_id,
            SevaDemand.deleted_at.is_(None),
        )
    ).first()


def _load_area_cache(db: Session, leaf_ids: set[str]) -> dict[str, SevaArea]:
    cache: dict[str, SevaArea] = {}
    pending = set(leaf_ids)
    for _ in range(10):
        pending -= cache.keys()
        if not pending:
            break
        rows = db.exec(select(SevaArea).where(SevaArea.id.in_(pending))).all()
        if not rows:
            break
        for area in rows:
            cache[area.id] = area
            if area.parent_id is not None:
                pending.add(area.parent_id)
    return cache


def _area_labels(
    db: Session,
    leaf_id: str,
    area_cache: dict[str, SevaArea] | None = None,
) -> dict[str, str | None]:
    cache = area_cache if area_cache is not None else {}
    leaf = cache.get(leaf_id) or db.get(SevaArea, leaf_id)
    if leaf is None:
        raise RuntimeError(f"Seva demand references missing area: {leaf_id}")
    category_id = category_name = area_id = area_name = None
    node: SevaArea | None = leaf
    seen: set[str] = set()
    while node is not None:
        if node.id in seen:
            raise RuntimeError(f"Seva demand references cyclic area: {leaf_id}")
        seen.add(node.id)
        if node.depth == 0:
            category_id, category_name = node.id, node.name
        elif node.depth == 1:
            area_id, area_name = node.id, node.name
        if node.parent_id is None:
            node = None
        else:
            node = cache.get(node.parent_id) or db.get(SevaArea, node.parent_id)
            if node is None:
                raise RuntimeError(f"Seva demand references missing area: {leaf_id}")
    return {
        "category_id": category_id,
        "category_name": category_name,
        "area_id": area_id,
        "area_name": area_name,
        "sub_area_id": leaf.id,
        "sub_area_name": leaf.name,
    }


def to_read(
    db: Session,
    demand: SevaDemand,
    centre_id: str,
    area_cache: dict[str, SevaArea] | None = None,
) -> SevaDemandRead:
    labels = _area_labels(db, demand.seva_area_id, area_cache)
    return SevaDemandRead(
        id=demand.id,
        event_id=demand.event_id,
        seva_area_id=demand.seva_area_id,
        required_count=demand.required_count,
        notes=demand.notes,
        centre_id=centre_id,
        **labels,
    )


def list_seva_demand(
    db: Session,
    *,
    allowed_centres: set[str] | None,
    event_id: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[SevaDemandRead]:
    """List non-deleted demand rows visible under centre scope (via event.centre_id)."""
    stmt = (
        select(SevaDemand, Event.centre_id)
        .join(Event, Event.id == SevaDemand.event_id)
        .where(SevaDemand.deleted_at.is_(None))
    )
    if event_id is not None:
        stmt = stmt.where(SevaDemand.event_id == event_id)
    if allowed_centres is not None:
        if not allowed_centres:
            return []
        stmt = stmt.where(Event.centre_id.in_(allowed_centres))
    rows = db.exec(
        stmt.order_by(SevaDemand.created_at.desc()).offset(offset).limit(limit + 1)
    ).all()
    if len(rows) > limit:
        raise ValueError(f"Seva demand list exceeds {limit} rows; narrow filters")
    area_cache = _load_area_cache(db, {demand.seva_area_id for demand, _ in rows})
    return [to_read(db, demand, centre_id, area_cache) for demand, centre_id in rows]


def get_seva_demand(db: Session, demand_id: str) -> tuple[SevaDemand, Event]:
    demand = db.get(SevaDemand, demand_id)
    if demand is None or demand.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Seva demand not found.")
    event = db.get(Event, demand.event_id)
    if event is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Demand event not found.")
    return demand, event


def create_seva_demand(
    db: Session,
    body: SevaDemandCreate,
    *,
    actor_id: str,
) -> SevaDemandRead:
    if body.required_count < 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="required_count must be >= 0.",
        )
    event = require_event(db, body.event_id)
    leaf = _require_assignable_leaf(db, body.seva_area_id)
    _assert_event_area_compatible(event, leaf, db)

    if _find_active_demand(db, event_id=body.event_id, seva_area_id=body.seva_area_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Active seva demand already exists for this event and area.",
        )

    notes = body.notes
    if notes is not None and len(notes) > 255:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="notes must be at most 255 characters.",
        )

    demand = SevaDemand(
        event_id=body.event_id,
        seva_area_id=body.seva_area_id,
        required_count=body.required_count,
        notes=notes,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(demand)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Active seva demand already exists for this event and area.",
        ) from exc
    audit_service.record_registered(
        db,
        action="seva_demand.create",
        entity_type="seva_demand",
        entity_id=demand.id,
        actor_id=actor_id,
        centre_id=event.centre_id,
        field="required_count",
        old_value=None,
        new_value=demand.required_count,
    )
    if notes is not None:
        audit_service.record_registered(
            db,
            action="seva_demand.create",
            entity_type="seva_demand",
            entity_id=demand.id,
            actor_id=actor_id,
            centre_id=event.centre_id,
            field="notes",
            old_value=None,
            new_value=notes,
        )
    db.commit()
    db.refresh(demand)
    return to_read(db, demand, event.centre_id)


def update_seva_demand(
    db: Session,
    demand_id: str,
    body: SevaDemandUpdate,
    *,
    actor_id: str,
) -> SevaDemandRead:
    demand, event = get_seva_demand(db, demand_id)
    _assert_active_event(event)
    data = body.model_dump(exclude_unset=True)
    if "required_count" in data:
        if data["required_count"] is None or data["required_count"] < 0:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="required_count must be >= 0.",
            )
    if "notes" in data and data["notes"] is not None and len(data["notes"]) > 255:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="notes must be at most 255 characters.",
        )

    old_count = demand.required_count
    old_notes = demand.notes
    if "required_count" in data:
        demand.required_count = data["required_count"]
    if "notes" in data:
        demand.notes = data["notes"]
    demand.updated_by = actor_id
    demand.updated_at = utc_now()
    db.add(demand)
    db.flush()

    if "required_count" in data and data["required_count"] != old_count:
        audit_service.record_registered(
            db,
            action="seva_demand.update",
            entity_type="seva_demand",
            entity_id=demand.id,
            actor_id=actor_id,
            centre_id=event.centre_id,
            field="required_count",
            old_value=old_count,
            new_value=demand.required_count,
        )
    if "notes" in data and data["notes"] != old_notes:
        audit_service.record_registered(
            db,
            action="seva_demand.update",
            entity_type="seva_demand",
            entity_id=demand.id,
            actor_id=actor_id,
            centre_id=event.centre_id,
            field="notes",
            old_value=old_notes,
            new_value=demand.notes,
        )
    db.commit()
    db.refresh(demand)
    return to_read(db, demand, event.centre_id)


def soft_delete_seva_demand(
    db: Session,
    demand_id: str,
    *,
    actor_id: str,
) -> None:
    demand, event = get_seva_demand(db, demand_id)
    _assert_active_event(event)
    demand.deleted_at = utc_now()
    demand.updated_by = actor_id
    demand.updated_at = utc_now()
    db.add(demand)
    db.flush()
    audit_service.record_registered(
        db,
        action="seva_demand.soft_delete",
        entity_type="seva_demand",
        entity_id=demand.id,
        actor_id=actor_id,
        centre_id=event.centre_id,
        field="deleted_at",
        old_value=None,
        new_value=demand.deleted_at,
    )
    db.commit()
