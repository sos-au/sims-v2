"""Centre-scoped event administration and active event selectors."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func
from sqlmodel import select

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    allowed_centre_ids_for_permission,
    require_permission,
)
from app.models.centre import Centre
from app.models.sangat_attendance import (
    SANGAT_ATTENDANCE_EVENT_NAME_TOKEN,
    SANGAT_ATTENDANCE_EVENT_TYPE_CODE,
)
from app.models.seva import Seva
from app.models.seva_area import (
    Event,
    EventCreate,
    EventRead,
    EventType,
    EventTypeCreate,
    EventTypeRead,
    EventTypeUpdate,
    EventUpdate,
)
from app.models.seva_demand import SevaDemand
from app.services import audit_service
router = APIRouter(prefix="/events", tags=["events"])


def _read_scope(
    access: CurrentAccess,
    centre_id: str | None,
    include_inactive: bool,
) -> list[str] | None:
    if include_inactive:
        return allowed_centre_ids_for_permission(access, "event.read", centre_id)

    return allowed_centre_ids_for_permission(access, "event.read", centre_id)


def _event_type_or_404(db: SessionDep, event_type_id: str) -> EventType:
    event_type = db.get(EventType, event_type_id)
    if event_type is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event type not found")
    if not event_type.is_active:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Event type is inactive",
        )
    return event_type


def _validate_update_dates(event: Event, updates: dict) -> None:
    start_date = updates.get("start_date", event.start_date)
    end_date = updates.get("end_date", event.end_date)
    if start_date is not None and end_date is not None and end_date < start_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Event end date must not be before start date",
        )



@router.get(
    "/event-types",
    response_model=list[EventTypeRead],
    dependencies=[Depends(require_permission("event.read"))],
)
def list_event_type_admin(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, include_inactive: bool = False
) -> list[EventTypeRead]:
    del current_user
    if "event_type.manage" not in access.permissions_for(None):
        raise HTTPException(status_code=403, detail="Requires permission: event_type.manage")
    stmt = select(EventType)
    if not include_inactive:
        stmt = stmt.where(EventType.is_active == True)  # noqa: E712
    return [EventTypeRead.model_validate(row, from_attributes=True) for row in db.exec(stmt).all()]


@router.post(
    "/event-types",
    response_model=EventTypeRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("event_type.manage"))],
)
def create_event_type(
    *, db: SessionDep, current_user: CurrentUser, body: EventTypeCreate
) -> EventTypeRead:
    if db.exec(select(EventType).where(EventType.code == body.code)).first() is not None:
        raise HTTPException(status_code=409, detail="Event type code already exists")
    row = EventType(code=body.code.strip(), name=body.name.strip(), created_by=current_user.id)
    db.add(row)
    db.commit()
    db.refresh(row)
    return EventTypeRead.model_validate(row, from_attributes=True)


@router.patch(
    "/event-types/{event_type_id}",
    response_model=EventTypeRead,
    dependencies=[Depends(require_permission("event_type.manage"))],
)
def update_event_type(
    *, db: SessionDep, current_user: CurrentUser, event_type_id: str, body: EventTypeUpdate
) -> EventTypeRead:
    row = db.get(EventType, event_type_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Event type not found")
    updates = body.model_dump(exclude_unset=True)
    if "code" in updates and updates["code"] != row.code:
        existing = db.exec(select(EventType).where(EventType.code == updates["code"])).first()
        if existing is not None:
            raise HTTPException(status_code=409, detail="Event type code already exists")
    for field, value in updates.items():
        setattr(row, field, value.strip() if isinstance(value, str) else value)
    row.updated_by = current_user.id
    db.add(row)
    db.commit()
    db.refresh(row)
    return EventTypeRead.model_validate(row, from_attributes=True)
@router.get(
    "",
    response_model=list[EventRead],
    dependencies=[Depends(require_permission("event.read"))],
)
def list_events(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    centre_id: str | None = Query(default=None),
    event_type: str | None = Query(default=None, description="Filter by event type code"),
    attendance_eligible: bool = Query(default=False),
    include_inactive: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0, le=100_000),
) -> list[EventRead]:
    del current_user
    centre_ids = _read_scope(access, centre_id, include_inactive)
    if centre_ids is not None and not centre_ids:
        return []

    stmt = select(Event)
    if centre_ids is not None:
        stmt = stmt.where(Event.centre_id.in_(centre_ids))
    if attendance_eligible:
        selected_type = db.exec(
            select(EventType).where(EventType.code == SANGAT_ATTENDANCE_EVENT_TYPE_CODE)
        ).first()
        if selected_type is None or not selected_type.is_active:
            return []
        stmt = stmt.where(
            Event.is_active == True,  # noqa: E712
            Event.event_type_id == selected_type.id,
            func.lower(Event.name).contains(SANGAT_ATTENDANCE_EVENT_NAME_TOKEN),
        )
    elif not include_inactive:
        stmt = stmt.where(Event.is_active == True)  # noqa: E712
    if event_type is not None:
        selected_type = db.exec(select(EventType).where(EventType.code == event_type)).first()
        if selected_type is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Event type with code '{event_type}' not found",
            )
        if not include_inactive and not selected_type.is_active:
            return []
        stmt = stmt.where(Event.event_type_id == selected_type.id)
    events = db.exec(
        stmt.order_by(Event.start_date, Event.name, Event.id).offset(offset).limit(limit)
    ).all()
    return [EventRead.model_validate(event, from_attributes=True) for event in events]


@router.get(
    "/{event_id}",
    response_model=EventRead,
    dependencies=[Depends(require_permission("event.read"))],
)
def get_event(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, event_id: str
) -> EventRead:
    del current_user
    event = db.get(Event, event_id)
    if event is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")
    allowed_centre_ids_for_permission(access, "event.read", event.centre_id)
    return EventRead.model_validate(event, from_attributes=True)


@router.post(
    "",
    response_model=EventRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("event.write"))],
)
def create_event(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, body: EventCreate
) -> EventRead:
    allowed_centre_ids_for_permission(access, "event.write", body.centre_id)
    centre = db.get(Centre, body.centre_id)
    if centre is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Centre not found")
    if not centre.is_active:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Centre is inactive"
        )
    _event_type_or_404(db, body.event_type_id)

    event = Event(
        **body.model_dump(),
        created_by=current_user.id,
        updated_by=current_user.id,
    )
    db.add(event)
    db.flush()
    audit_service.record_registered(
        db,
        action="event.create",
        entity_type="event",
        entity_id=event.id,
        actor_id=current_user.id,
        centre_id=event.centre_id,
        field="name",
        new_value=event.name,
    )
    db.commit()
    db.refresh(event)
    return EventRead.model_validate(event, from_attributes=True)


@router.patch(
    "/{event_id}",
    response_model=EventRead,
    dependencies=[Depends(require_permission("event.write"))],
)
def update_event(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    event_id: str,
    body: EventUpdate,
) -> EventRead:
    event = db.get(Event, event_id)
    if event is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")
    allowed_centre_ids_for_permission(access, "event.write", event.centre_id)
    updates = body.model_dump(exclude_unset=True)
    _validate_update_dates(event, updates)
    if "event_type_id" in updates:
        _event_type_or_404(db, updates["event_type_id"])
        if updates["event_type_id"] != event.event_type_id:
            has_assignments = db.exec(select(Seva.id).where(Seva.event_id == event.id)).first()
            has_demand = db.exec(
                select(SevaDemand.id).where(SevaDemand.event_id == event.id)
            ).first()
            if has_assignments is not None or has_demand is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Event type cannot change after seva or demand records exist",
                )

    before = {
        "event_type_id": event.event_type_id,
        "name": event.name,
        "start_date": event.start_date,
        "end_date": event.end_date,
        "is_active": event.is_active,
        "notes": event.notes,
    }
    for field, value in updates.items():
        setattr(event, field, value)
    event.updated_by = current_user.id
    db.add(event)
    after = {
        "event_type_id": event.event_type_id,
        "name": event.name,
        "start_date": event.start_date,
        "end_date": event.end_date,
        "is_active": event.is_active,
        "notes": event.notes,
    }
    audit_service.record_field_changes(
        db,
        entity_type="event",
        entity_id=event.id,
        actor_id=current_user.id,
        centre_id=event.centre_id,
        before=before,
        after=after,
        action="event.update",
    )
    db.commit()
    db.refresh(event)
    return EventRead.model_validate(event, from_attributes=True)
