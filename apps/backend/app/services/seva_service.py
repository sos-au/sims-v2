"""Seva management service — list / create / update a sevadar's seva.

Keeps the nontrivial logic (area-name resolution, explicit Event validation,
enum validation) out of the route handlers in ``app/api/routes/seva.py``.

Domain notes:
- A ``seva`` row is (sevadar_id, event_id, seva_area_id, role, status,
  start_date, end_date).  ``event_id`` and ``seva_area_id`` are NOT NULL.
- Create requires an explicit ``event_id`` (Spec 06). Routine writes must not
  auto-select the first active centre event by name.
- ``seva_area`` is a 3-level tree: depth0=category, depth1=area,
  depth2=sub-area (LEAF).  ``seva.seva_area_id`` points at a depth-2 leaf.
  Each node carries an ``event_type_id``.
- A sevadar's centre is resolved via sevadar -> sangat -> centre. Sangat is
  read via raw SQL because the legacy mixed-case ``title`` enum breaks ORM
  ``Sangat`` loads.
- "Attendance Register" rows are admin noise and are excluded from the list,
  mirroring the seva-history behaviour.
"""

from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlmodel import Field, SQLModel, select

from app.models.attendance import AttendanceSource, SevadarAttendance
from app.models.seva import Seva, SevaRole, SevaStatus
from app.models.seva_area import Event, SevaArea
from app.models.sevadar import Sevadar, SevadarStatus
from app.services import audit_service
from app.services.catalogue_scope import resolve_catalogue_centre
from app.services.sevadar_centre import assert_sevadar_may_operate_at

# Administrative seva-area names excluded from the management list (same set the
# sevadar seva-history view excludes).
EXCLUDED_AREA_NAMES = {"Attendance Register"}


def assert_sevadar_active_for_seva(db, sevadar_id: str) -> None:
    """Reject Active Seva unless the linked Sevadar is Active."""
    sevadar = db.get(Sevadar, sevadar_id)
    if sevadar is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sevadar not found.",
        )
    if sevadar.status is not SevadarStatus.ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Only Active Sevadars may receive Active Seva.",
        )


def assert_no_active_seva_before_status_change(
    db, sevadar_id: str, target_status: SevadarStatus | str
) -> None:
    """Reject a non-Active Sevadar status while Active Seva exists."""
    target_value = (
        target_status.value if isinstance(target_status, SevadarStatus) else target_status
    )
    if target_value == SevadarStatus.ACTIVE.value:
        return
    active_seva = db.exec(
        select(Seva).where(
            Seva.sevadar_id == sevadar_id,
            Seva.status == SevaStatus.ACTIVE,
            Seva.deleted_at.is_(None),
        )
    ).first()
    if active_seva is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A Sevadar with active Seva cannot be changed to a non-Active status.",
        )


def assert_no_open_attendance_before_status_change(
    db, sevadar_id: str, target_status: SevadarStatus | str
) -> None:
    """Reject a non-Active Sevadar status while attendance is open."""
    target_value = (
        target_status.value if isinstance(target_status, SevadarStatus) else target_status
    )
    if target_value == SevadarStatus.ACTIVE.value:
        return
    dialect = db.get_bind().dialect.name
    if dialect == "sqlite":
        db.execute(
            text("UPDATE sevadar SET updated_at = updated_at WHERE id = :sid"),
            {"sid": sevadar_id},
        )
    else:
        db.execute(
            text("SELECT id FROM sevadar WHERE id = :sid FOR UPDATE"),
            {"sid": sevadar_id},
        )
    # An open imported v1 row is history; staff cannot check it out live.
    open_attendance = db.exec(
        select(SevadarAttendance).where(
            SevadarAttendance.sevadar_id == sevadar_id,
            SevadarAttendance.end_time.is_(None),
            SevadarAttendance.deleted_at.is_(None),
            SevadarAttendance.source != AttendanceSource.LEGACY,
        )
    ).first()
    if open_attendance is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "This sevadar is checked in. Check the sevadar out before you change the status."
            ),
        )


# ---------------------------------------------------------------------------
# API schemas
# ---------------------------------------------------------------------------


#: Free-text comment cap shared by create and update request validation.
COMMENTS_MAX_LENGTH = 500


class SevaRecord(SQLModel):
    """One seva row, enriched with resolved area names + event name."""

    id: str
    seva_area_id: str
    category: Optional[str] = None
    area: Optional[str] = None
    sub_area: Optional[str] = None
    role: str
    status: str
    start_date: Optional[str] = None  # ISO yyyy-mm-dd or null
    end_date: Optional[str] = None
    event_id: str
    event_name: Optional[str] = None
    comments: Optional[str] = None


class SevaCreateBody(SQLModel):
    """Create body — Spec 06 requires an explicit Event (no auto-pick by name)."""

    event_id: str
    seva_area_id: str
    role: SevaRole = SevaRole.SEVADAR
    start_date: Optional[date] = None
    comments: Optional[str] = Field(default=None, max_length=COMMENTS_MAX_LENGTH)


class SevaUpdateBody(SQLModel):
    seva_area_id: Optional[str] = None
    role: Optional[SevaRole] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    status: Optional[str] = None
    comments: Optional[str] = Field(default=None, max_length=COMMENTS_MAX_LENGTH)


#: Cap on one atomic bulk operation (matches the bulk-assign picker cap).
MAX_BULK_SEVA_IDS = 200


class BulkSevaAssignBody(SevaCreateBody):
    """Assign the same seva (event + area + role) to many sevadars, atomically."""

    sevadar_ids: list[str] = Field(min_length=1, max_length=MAX_BULK_SEVA_IDS)


class BulkSevaFinishBody(SQLModel):
    """Finish (close) many seva assignments with a shared end date, atomically."""

    seva_ids: list[str] = Field(min_length=1, max_length=MAX_BULK_SEVA_IDS)
    end_date: date


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _resolve_area_names(
    db, area_id: str | None
) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """Walk leaf -> area -> category, returning (category, area, sub_area).

    Mirrors ``sevadars._resolve_area_names`` but returns a plain tuple so this
    module stays free of the sevadars route's response schema.
    """
    if area_id is None:
        return None, None, None
    leaf = db.get(SevaArea, area_id)
    if leaf is None:
        return None, None, None
    if leaf.depth == 2:
        area_node = db.get(SevaArea, leaf.parent_id)
        category_node = db.get(SevaArea, area_node.parent_id) if area_node else None
        return (
            category_node.name if category_node else None,
            area_node.name if area_node else None,
            leaf.name,
        )
    if leaf.depth == 1:
        parent = db.get(SevaArea, leaf.parent_id)
        return (parent.name if parent else None, leaf.name, None)
    return (leaf.name, None, None)


def _to_record(db, seva: Seva) -> SevaRecord:
    """Build the enriched API record for a single seva row."""
    category, area, sub_area = _resolve_area_names(db, seva.seva_area_id)
    event = db.get(Event, seva.event_id)
    return SevaRecord(
        id=seva.id,
        seva_area_id=seva.seva_area_id,
        category=category,
        area=area,
        sub_area=sub_area,
        role=seva.role.value,
        status=seva.status.value,
        start_date=seva.start_date.isoformat() if seva.start_date else None,
        end_date=seva.end_date.isoformat() if seva.end_date else None,
        event_id=seva.event_id,
        event_name=event.name if event else None,
        comments=seva.comments,
    )


def _normalise_comments(value: Optional[str]) -> Optional[str]:
    """Trim the comment; treat a blank string as clearing it."""
    if value is None:
        return None
    trimmed = value.strip()
    return trimmed or None


def _parse_role(value: str | SevaRole) -> SevaRole:
    try:
        return SevaRole(value)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Invalid role: {value}. Allowed: {[r.value for r in SevaRole]}",
        )


def _parse_status(value: str) -> SevaStatus:
    try:
        return SevaStatus(value)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Invalid status: {value}. Allowed: {[s.value for s in SevaStatus]}",
        )


def _require_leaf_area(db, seva_area_id: str) -> SevaArea:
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
    if leaf.depth != 2:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="seva_area_id must reference a depth-2 leaf.",
        )
    return leaf


def _require_assignable_event(db, event_id: str, *, sevadar_id: str, leaf: SevaArea) -> Event:
    """Load and validate the explicit Event for a create (Spec 06)."""
    event = db.get(Event, event_id)
    if event is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="event_id not found.",
        )
    if not event.is_active:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Event is inactive.",
        )
    assert_sevadar_may_operate_at(db, sevadar_id=sevadar_id, centre_id=event.centre_id)
    if leaf.parent_centre_id != resolve_catalogue_centre(db, event.centre_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Seva area belongs to a different centre catalogue.",
        )
    if event.event_type_id != leaf.event_type_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Event and seva area must share a compatible event type.",
        )
    return event


def _assert_event_area_compatible(db, event_id: str, area: SevaArea) -> None:
    event = db.get(Event, event_id)
    if event is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="event_id not found.",
        )
    if not area.is_active or area.depth != 2:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="seva_area_id must reference an active depth-2 leaf.",
        )
    if event.event_type_id != area.event_type_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Event and seva area must share a compatible event type.",
        )
    if area.parent_centre_id != resolve_catalogue_centre(db, event.centre_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Seva area belongs to a different centre catalogue.",
        )


# ---------------------------------------------------------------------------
# Service operations
# ---------------------------------------------------------------------------


def list_seva_for_sevadar(db, sevadar_id: str) -> list[SevaRecord]:
    """All seva for the sevadar (active + past), newest first.

    Excludes the Attendance Register admin artifact (same as seva history).
    """
    sevas = db.exec(
        select(Seva)
        .where(Seva.sevadar_id == sevadar_id, Seva.deleted_at.is_(None))
        .order_by(Seva.start_date.desc())
    ).all()
    records: list[SevaRecord] = []
    for seva in sevas:
        node = db.get(SevaArea, seva.seva_area_id)
        if node is not None and node.name in EXCLUDED_AREA_NAMES:
            continue
        records.append(_to_record(db, seva))
    return records


def create_seva_for_sevadar(
    db, sevadar_id: str, body: SevaCreateBody, current_user_id: str
) -> SevaRecord:
    """Create an ACTIVE seva for the sevadar with an explicit Event.

    Spec 06 / Decision 025: allocation context is the supplied ``event_id``.
    Do not auto-select the first active centre event by name. Event must be
    active, at the sevadar's home or an active placement centre, and share the
    leaf's event type.
    """
    seva = _create_seva_row(db, sevadar_id, body, current_user_id)
    db.commit()
    db.refresh(seva)
    return _to_record(db, seva)


def _validate_new_seva(
    db, sevadar_id: str, body: SevaCreateBody
) -> tuple[SevaArea, SevaRole, Event]:
    """Read-only validation for a create; returns the resolved (leaf, role, event)."""
    assert_sevadar_active_for_seva(db, sevadar_id)
    leaf = _require_leaf_area(db, body.seva_area_id)
    role = _parse_role(body.role)
    event = _require_assignable_event(db, body.event_id, sevadar_id=sevadar_id, leaf=leaf)
    return leaf, role, event


def _insert_seva(
    db,
    sevadar_id: str,
    body: SevaCreateBody,
    current_user_id: str,
    *,
    leaf: SevaArea,
    role: SevaRole,
    event: Event,
) -> Seva:
    """Insert one ACTIVE seva row + audit entry. Does not commit."""
    seva = Seva(
        sevadar_id=sevadar_id,
        event_id=event.id,
        seva_area_id=body.seva_area_id,
        role=role,
        status=SevaStatus.ACTIVE,
        start_date=body.start_date,
        comments=_normalise_comments(body.comments),
        created_by=current_user_id,
        updated_by=current_user_id,
    )
    db.add(seva)
    db.flush()
    audit_service.record_registered(
        db,
        action="seva.create",
        entity_type="seva",
        entity_id=seva.id,
        actor_id=current_user_id,
        centre_id=event.centre_id,
        field="seva_area_id",
        old_value=None,
        new_value=body.seva_area_id,
    )
    return seva


def _create_seva_row(db, sevadar_id: str, body: SevaCreateBody, current_user_id: str) -> Seva:
    leaf, role, event = _validate_new_seva(db, sevadar_id, body)
    return _insert_seva(db, sevadar_id, body, current_user_id, leaf=leaf, role=role, event=event)


def bulk_create_seva(
    db, sevadar_ids: list[str], body: SevaCreateBody, current_user_id: str
) -> list[SevaRecord]:
    """Assign the same seva to many sevadars — all-or-nothing (legacy semantics).

    Validates every sevadar before inserting anything, inserts row-by-row,
    then commits exactly once. Any failure rolls the whole batch back,
    including audit rows.
    """
    if len(set(sevadar_ids)) != len(sevadar_ids):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Duplicate sevadar_ids in bulk assign request.",
        )
    try:
        plans = []
        for sevadar_id in sevadar_ids:
            try:
                plans.append(_validate_new_seva(db, sevadar_id, body))
            except HTTPException as exc:
                raise HTTPException(
                    status_code=exc.status_code,
                    detail=f"Sevadar {sevadar_id}: {exc.detail}",
                ) from exc
        created = [
            _insert_seva(db, sevadar_id, body, current_user_id, leaf=leaf, role=role, event=event)
            for sevadar_id, (leaf, role, event) in zip(sevadar_ids, plans, strict=True)
        ]
        db.commit()
    except Exception:
        db.rollback()
        raise
    return [_to_record(db, seva) for seva in created]


def update_seva(db, seva_id: str, body: SevaUpdateBody, current_user_id: str) -> SevaRecord:
    """Patch seva fields (edit + finish). Validates role/status/area."""
    seva = _apply_seva_update(db, seva_id, body, current_user_id)
    db.commit()
    db.refresh(seva)
    return _to_record(db, seva)


def bulk_finish_seva(
    db, seva_ids: list[str], end_date: date, current_user_id: str
) -> list[SevaRecord]:
    """Finish (close) many seva — all-or-nothing (legacy semantics).

    Validates every assignment before changing anything, applies row-by-row,
    then commits exactly once. Any failure rolls the whole batch back,
    including audit rows.
    """
    if len(set(seva_ids)) != len(seva_ids):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Duplicate seva_ids in bulk finish request.",
        )
    body = SevaUpdateBody(status=SevaStatus.CLOSED.value, end_date=end_date)
    try:
        for seva_id in seva_ids:
            try:
                seva = db.get(Seva, seva_id)
                if seva is None or seva.deleted_at is not None:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail="Seva not found.",
                    )
                event = db.get(Event, seva.event_id)
                if event is None:
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                        detail="event_id not found.",
                    )
                assert_sevadar_may_operate_at(
                    db, sevadar_id=seva.sevadar_id, centre_id=event.centre_id
                )
            except HTTPException as exc:
                raise HTTPException(
                    status_code=exc.status_code,
                    detail=f"Seva {seva_id}: {exc.detail}",
                ) from exc
        updated = [_apply_seva_update(db, seva_id, body, current_user_id) for seva_id in seva_ids]
        db.commit()
    except Exception:
        db.rollback()
        raise
    return [_to_record(db, seva) for seva in updated]


def _apply_seva_update(db, seva_id: str, body: SevaUpdateBody, current_user_id: str) -> Seva:
    """Apply a patch to one seva row + audit entries. Does not commit."""
    seva = db.get(Seva, seva_id)
    if seva is None or seva.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Seva not found.")

    data = body.model_dump(exclude_unset=True)
    event = db.get(Event, seva.event_id)
    if event is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="event_id not found.",
        )
    centre_id = event.centre_id
    assert_sevadar_may_operate_at(db, sevadar_id=seva.sevadar_id, centre_id=centre_id)
    before = {
        "seva_area_id": seva.seva_area_id,
        "role": seva.role,
        "status": seva.status,
        "start_date": seva.start_date,
        "end_date": seva.end_date,
        "comments": seva.comments,
    }

    if "seva_area_id" in data and data["seva_area_id"] is not None:
        area = _require_leaf_area(db, data["seva_area_id"])
        _assert_event_area_compatible(db, seva.event_id, area)
        seva.seva_area_id = data["seva_area_id"]
    if "role" in data and data["role"] is not None:
        seva.role = _parse_role(data["role"])
    if "status" in data and data["status"] is not None:
        next_status = _parse_status(data["status"])
        if next_status is SevaStatus.ACTIVE:
            assert_sevadar_active_for_seva(db, seva.sevadar_id)
        seva.status = next_status
    if "start_date" in data:
        seva.start_date = data["start_date"]
    if "end_date" in data:
        seva.end_date = data["end_date"]
    if "comments" in data:
        seva.comments = _normalise_comments(data["comments"])

    seva.updated_by = current_user_id
    db.add(seva)
    after = {
        "seva_area_id": seva.seva_area_id,
        "role": seva.role,
        "status": seva.status,
        "start_date": seva.start_date,
        "end_date": seva.end_date,
        "comments": seva.comments,
    }
    audit_service.record_field_changes(
        db,
        entity_type="seva",
        entity_id=seva.id,
        actor_id=current_user_id,
        centre_id=centre_id,
        before=before,
        after=after,
        action="seva.update",
    )
    return seva
