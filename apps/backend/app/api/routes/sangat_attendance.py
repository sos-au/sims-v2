"""Sangat attendance endpoints — aggregate congregation headcounts.

GET   /sangat-attendance            — list entries (filter by centre_id / date range)
POST  /sangat-attendance            — record one day's headcount for a centre
PATCH /sangat-attendance/{id}       — edit an entry
GET   /sangat-attendance/export     — CSV of entries matching the same filters as the list

Sangat attendance is a manually-entered aggregate headcount (cars, adults,
children by zone), not a per-person record — the legacy system never tracked
individual congregation attendance, only totals. Recorded per centre and date:
one headcount per centre per day.
"""

from __future__ import annotations

import csv
import io
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    allowed_centre_ids,
    allowed_centre_ids_for_permission,
    require_permission,
    require_privileged_permission,
)
from app.core.time import centre_today
from app.models.base import new_uuid
from app.models.centre import Centre
from app.models.sangat_attendance import (
    SangatAttendance,
    SangatAttendanceCreate,
    SangatAttendanceListResponse,
    SangatAttendanceRecord,
    SangatAttendanceUpdate,
)
from app.services import audit_service
from app.services.audit_explorer import csv_neutralise
from app.services.display_time import export_date_or_blank

router = APIRouter(tags=["sangat-attendance"])
SANGAT_ATTENDANCE_EXPORT_MAX_ROWS = 10_000

_COUNT_FIELDS = (
    "cars",
    "adults_main_hall",
    "adults_family_area",
    "children_family_area",
    "children_story_time",
    "children_life_talk",
    "sangat_in_buses",
)


def _assert_has_counts(**counts: int) -> None:
    if all(int(counts.get(field, 0) or 0) == 0 for field in _COUNT_FIELDS):
        raise HTTPException(
            status_code=422,
            detail="Enter at least one non-zero headcount before recording attendance",
        )


def _record(row) -> SangatAttendanceRecord:
    total_adults = row.adults_main_hall + row.adults_family_area + row.children_life_talk
    total_children = row.children_family_area + row.children_story_time
    return SangatAttendanceRecord(
        id=row.id,
        centre_id=row.centre_id,
        attendance_date=row.attendance_date,
        cars=row.cars,
        adults_main_hall=row.adults_main_hall,
        adults_family_area=row.adults_family_area,
        children_family_area=row.children_family_area,
        children_story_time=row.children_story_time,
        children_life_talk=row.children_life_talk,
        sangat_in_buses=row.sangat_in_buses,
        total_adults=total_adults,
        total_children=total_children,
        comments=row.comments,
    )


def _is_duplicate_date_conflict(exc: IntegrityError) -> bool:
    detail = str(exc.orig).lower()
    return "uq_sangat_attendance_centre_date" in detail or (
        "sangat_attendance.centre_id" in detail and "sangat_attendance.attendance_date" in detail
    )


def _validate_attendance_date(db: SessionDep, centre_id: str, attendance_date: date) -> None:
    if attendance_date > centre_today(db, centre_id):
        raise HTTPException(status_code=422, detail="Attendance date cannot be in the future")


_FROM = "FROM sangat_attendance sa"
_SELECT = (
    "SELECT sa.id, sa.centre_id, c.name AS centre_name, sa.attendance_date, "
    "sa.cars, sa.adults_main_hall, sa.adults_family_area, sa.children_family_area, "
    "sa.children_story_time, sa.children_life_talk, sa.sangat_in_buses, sa.comments "
    "FROM sangat_attendance sa JOIN centre c ON c.id = sa.centre_id"
)


def _sangat_where(
    access,
    centre_id: str | None,
    date_from: date | None,
    date_to: date | None,
    permission: str | None = None,
) -> tuple[list[str], dict] | None:
    """Shared filter-building for the list + CSV export. Returns ``None`` if
    the caller's centre scope is empty."""
    scoped = (
        allowed_centre_ids_for_permission(access, permission, centre_id)
        if permission
        else allowed_centre_ids(access, centre_id)
    )
    if scoped is not None and not scoped:
        return None

    where = ["1=1"]
    params: dict = {}
    if scoped is not None:
        ph = ",".join(f":c{i}" for i in range(len(scoped)))
        where.append(f"sa.centre_id IN ({ph})")
        for i, cid in enumerate(scoped):
            params[f"c{i}"] = cid
    if date_from is not None:
        where.append("sa.attendance_date >= :dfrom")
        params["dfrom"] = date_from
    if date_to is not None:
        where.append("sa.attendance_date <= :dto")
        params["dto"] = date_to
    return where, params


@router.get(
    "/sangat-attendance",
    response_model=SangatAttendanceListResponse,
    dependencies=[Depends(require_permission("sangat_attendance.read"))],
)
def list_sangat_attendance(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    centre_id: str | None = Query(default=None),
    date_from: date | None = Query(default=None, alias="from"),
    date_to: date | None = Query(default=None, alias="to"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0, le=100_000),
) -> SangatAttendanceListResponse:
    filters = _sangat_where(
        access,
        centre_id,
        date_from,
        date_to,
        permission="sangat_attendance.read",
    )
    if filters is None:
        return SangatAttendanceListResponse(total=0, items=[])
    where, params = filters
    w = " AND ".join(where)

    total = db.execute(text(f"SELECT COUNT(*) {_FROM} WHERE {w}"), params).scalar()
    rows = db.execute(
        text(
            f"{_SELECT} WHERE {w} "
            "ORDER BY sa.attendance_date DESC, sa.id DESC LIMIT :lim OFFSET :off"
        ),
        {**params, "lim": limit, "off": offset},
    ).all()
    return SangatAttendanceListResponse(total=int(total or 0), items=[_record(r) for r in rows])


@router.get(
    "/sangat-attendance/export",
    dependencies=[Depends(require_privileged_permission("sangat_attendance.export"))],
)
def export_sangat_attendance_csv(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    centre_id: str | None = Query(default=None),
    date_from: date | None = Query(default=None, alias="from"),
    date_to: date | None = Query(default=None, alias="to"),
) -> StreamingResponse:
    """CSV of at most 10,000 entries matching the list filters, newest first."""
    export_scope = allowed_centre_ids_for_permission(access, "sangat_attendance.export", centre_id)
    if centre_id is not None and db.get(Centre, centre_id) is None:
        raise HTTPException(status_code=422, detail="centre_id not found")
    filters = _sangat_where(
        access,
        centre_id,
        date_from,
        date_to,
        permission="sangat_attendance.export",
    )
    buf = io.StringIO()
    writer = csv.writer(buf)
    export_row_count = 0
    headers = [
        "Centre",
        "Date",
        "Cars",
        "Adults (Main Hall)",
        "Adults (Family Area)",
        "Children (Family Area)",
        "Children (Story Time)",
        "Children (Life Talk)",
        "Sangat in Buses",
        "Total Adults",
        "Total Children",
        "Comments",
    ]
    writer.writerow(headers)

    if filters is not None:
        where, params = filters
        w = " AND ".join(where)
        rows = db.execute(
            text(f"{_SELECT} WHERE {w} ORDER BY sa.attendance_date DESC, sa.id DESC LIMIT :lim"),
            {**params, "lim": SANGAT_ATTENDANCE_EXPORT_MAX_ROWS + 1},
        ).all()
        if len(rows) > SANGAT_ATTENDANCE_EXPORT_MAX_ROWS:
            raise HTTPException(
                status_code=422,
                detail="Export exceeds 10,000 rows; narrow the date range or centre filter",
            )
        export_row_count = len(rows)
        for r in rows:
            rec = _record(r)
            writer.writerow(
                [
                    csv_neutralise(r.centre_name),
                    csv_neutralise(export_date_or_blank(rec.attendance_date)),
                    csv_neutralise(rec.cars),
                    csv_neutralise(rec.adults_main_hall),
                    csv_neutralise(rec.adults_family_area),
                    csv_neutralise(rec.children_family_area),
                    csv_neutralise(rec.children_story_time),
                    csv_neutralise(rec.children_life_talk),
                    csv_neutralise(rec.sangat_in_buses),
                    csv_neutralise(rec.total_adults),
                    csv_neutralise(rec.total_children),
                    csv_neutralise(rec.comments),
                ]
            )

    buf.seek(0)
    fname = f"sangat_attendance_{date_from or 'all'}_{date_to or 'all'}.csv"
    audit_service.record_audit(
        db,
        entity_type="sangat_attendance_export",
        entity_id=new_uuid(),
        action="sangat_attendance.export",
        actor_id=current_user.id,
        centre_id=centre_id,
        field="export",
        old_value={
            "centres": "national" if export_scope is None else sorted(export_scope),
            "from": date_from,
            "to": date_to,
        },
        new_value=f"rows:{export_row_count}",
    )
    db.commit()
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.post(
    "/sangat-attendance",
    response_model=SangatAttendanceRecord,
    status_code=201,
    responses={409: {"description": "Attendance already exists for centre and date"}},
    dependencies=[Depends(require_permission("sangat_attendance.write"))],
)
def create_sangat_attendance(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    body: SangatAttendanceCreate,
) -> SangatAttendanceRecord:
    allowed_centre_ids_for_permission(access, "sangat_attendance.write", body.centre_id)
    centre = db.get(Centre, body.centre_id)
    if centre is None:
        raise HTTPException(status_code=404, detail="Centre not found")
    if not centre.is_active:
        raise HTTPException(status_code=422, detail="Centre is inactive")
    _validate_attendance_date(db, body.centre_id, body.attendance_date)
    _assert_has_counts(
        cars=body.cars,
        adults_main_hall=body.adults_main_hall,
        adults_family_area=body.adults_family_area,
        children_family_area=body.children_family_area,
        children_story_time=body.children_story_time,
        children_life_talk=body.children_life_talk,
        sangat_in_buses=body.sangat_in_buses,
    )

    existing = db.execute(
        text("SELECT id FROM sangat_attendance WHERE centre_id = :cid AND attendance_date = :d"),
        {"cid": body.centre_id, "d": body.attendance_date},
    ).first()
    if existing:
        raise HTTPException(
            status_code=409, detail="Attendance for this centre and date is already recorded"
        )

    entry = SangatAttendance(
        centre_id=body.centre_id,
        attendance_date=body.attendance_date,
        cars=body.cars,
        adults_main_hall=body.adults_main_hall,
        adults_family_area=body.adults_family_area,
        children_family_area=body.children_family_area,
        children_story_time=body.children_story_time,
        children_life_talk=body.children_life_talk,
        sangat_in_buses=body.sangat_in_buses,
        comments=body.comments,
        created_by=current_user.id,
    )
    db.add(entry)
    try:
        db.flush()
        audit_service.record_registered(
            db,
            action="sangat_attendance.create",
            entity_type="sangat_attendance",
            entity_id=entry.id,
            actor_id=current_user.id,
            centre_id=body.centre_id,
            field="attendance_date",
            old_value=None,
            new_value=body.attendance_date,
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if not _is_duplicate_date_conflict(exc):
            raise
        raise HTTPException(
            status_code=409,
            detail="Attendance for this centre and date conflicts with an existing record",
        ) from exc
    row = db.execute(text(f"{_SELECT} WHERE sa.id = :id"), {"id": entry.id}).first()
    return _record(row)


@router.patch(
    "/sangat-attendance/{entry_id}",
    response_model=SangatAttendanceRecord,
    responses={409: {"description": "Attendance already exists for centre and date"}},
    dependencies=[Depends(require_permission("sangat_attendance.write"))],
)
def update_sangat_attendance(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    entry_id: str,
    body: SangatAttendanceUpdate,
) -> SangatAttendanceRecord:
    entry = db.get(SangatAttendance, entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Entry not found")
    allowed_centre_ids_for_permission(access, "sangat_attendance.write", entry.centre_id)
    centre = db.get(Centre, entry.centre_id)
    if centre is not None and not centre.is_active:
        raise HTTPException(status_code=422, detail="Centre is inactive")
    actor_id = current_user.id
    if body.attendance_date is not None:
        _validate_attendance_date(db, entry.centre_id, body.attendance_date)

    before = {
        "cars": entry.cars,
        "adults_main_hall": entry.adults_main_hall,
        "adults_family_area": entry.adults_family_area,
        "children_family_area": entry.children_family_area,
        "children_story_time": entry.children_story_time,
        "children_life_talk": entry.children_life_talk,
        "sangat_in_buses": entry.sangat_in_buses,
        "comments": entry.comments,
        "attendance_date": entry.attendance_date,
    }
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(entry, field, value)
    _assert_has_counts(
        cars=entry.cars,
        adults_main_hall=entry.adults_main_hall,
        adults_family_area=entry.adults_family_area,
        children_family_area=entry.children_family_area,
        children_story_time=entry.children_story_time,
        children_life_talk=entry.children_life_talk,
        sangat_in_buses=entry.sangat_in_buses,
    )
    entry.updated_by = actor_id
    db.add(entry)
    after = {
        "cars": entry.cars,
        "adults_main_hall": entry.adults_main_hall,
        "adults_family_area": entry.adults_family_area,
        "children_family_area": entry.children_family_area,
        "children_story_time": entry.children_story_time,
        "children_life_talk": entry.children_life_talk,
        "sangat_in_buses": entry.sangat_in_buses,
        "comments": entry.comments,
        "attendance_date": entry.attendance_date,
    }
    try:
        db.flush()
        audit_service.record_field_changes(
            db,
            entity_type="sangat_attendance",
            entity_id=entry.id,
            actor_id=actor_id,
            centre_id=entry.centre_id,
            before=before,
            after=after,
            action="sangat_attendance.update",
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if not _is_duplicate_date_conflict(exc):
            raise
        raise HTTPException(
            status_code=409,
            detail="Attendance update conflicts with an existing record",
        ) from exc
    row = db.execute(text(f"{_SELECT} WHERE sa.id = :id"), {"id": entry_id}).first()
    return _record(row)


@router.delete(
    "/sangat-attendance/{entry_id}",
    status_code=204,
    dependencies=[Depends(require_permission("sangat_attendance.delete"))],
)
def delete_sangat_attendance(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    entry_id: str,
) -> None:
    entry = db.get(SangatAttendance, entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Entry not found")
    allowed_centre_ids_for_permission(access, "sangat_attendance.delete", entry.centre_id)
    audit_service.record_registered(
        db,
        action="sangat_attendance.delete",
        entity_type="sangat_attendance",
        entity_id=entry.id,
        actor_id=current_user.id,
        centre_id=entry.centre_id,
        field="attendance_date",
        old_value=entry.attendance_date,
        new_value=None,
    )
    db.delete(entry)
    db.commit()
