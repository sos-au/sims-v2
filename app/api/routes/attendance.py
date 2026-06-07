"""Sevadar attendance endpoints.

GET  /sevadars/{id}/attendance  — attendance history (newest first) + summary roll-up
POST /sevadars/{id}/attendance  — record attendance (manual entry or QR check-in)

Attendance is linked to the SEVADAR (not a seva). ``seva_area_id`` is optional
context; on a check-in we stamp it from the sevadar's active seva when known.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    assert_centre_access,
    require_permission,
)
from app.models.attendance import (
    AttendanceCreate,
    AttendanceListResponse,
    AttendanceRecord,
    AttendanceSummary,
    SevadarAttendance,
)

router = APIRouter(prefix="/sevadars", tags=["attendance"])


def _sevadar_centre_id(db, sevadar_id: str) -> str | None:
    """Owning centre of a sevadar (via their member), for access scoping."""
    row = db.execute(
        text(
            "SELECT m.centre_id FROM sevadar s JOIN member m ON m.id = s.member_id "
            "WHERE s.id = :sid"
        ),
        {"sid": sevadar_id},
    ).first()
    return row[0] if row else None


def _record(row) -> AttendanceRecord:
    return AttendanceRecord(
        id=row.id,
        sevadar_id=row.sevadar_id,
        seva_area=row.area_name,
        scheduled_time=row.scheduled_time,
        start_time=row.start_time,
        end_time=row.end_time,
        duration_minutes=int(row.dur) if row.dur is not None else None,
        source=row.source,
    )


@router.get(
    "/{sevadar_id}/attendance",
    dependencies=[Depends(require_permission("attendance.read"))],
)
def list_attendance(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    limit: int = Query(default=50, le=200),
    offset: int = Query(default=0),
) -> AttendanceListResponse:
    """Paginated attendance history + a summary roll-up for one sevadar."""
    centre = _sevadar_centre_id(db, sevadar_id)
    if centre is None:
        raise HTTPException(status_code=404, detail="Sevadar not found")
    assert_centre_access(access, centre)

    srow = db.execute(
        text(
            """
            SELECT COUNT(*) AS n,
                   COALESCE(SUM(TIMESTAMPDIFF(MINUTE, start_time, end_time)), 0) AS mins,
                   MAX(start_time) AS last_at,
                   MIN(start_time) AS first_at,
                   SUM(CASE WHEN YEAR(start_time) = YEAR(CURDATE()) THEN 1 ELSE 0 END) AS this_year
            FROM sevadar_attendance
            WHERE sevadar_id = :sid AND deleted_at IS NULL
            """
        ),
        {"sid": sevadar_id},
    ).first()
    total = int(srow.n or 0)
    summary = AttendanceSummary(
        total_sessions=total,
        total_hours=round(float(srow.mins or 0) / 60, 1),
        last_attended=srow.last_at,
        first_attended=srow.first_at,
        sessions_this_year=int(srow.this_year or 0),
    )

    rows = db.execute(
        text(
            """
            SELECT a.id, a.sevadar_id, a.scheduled_time, a.start_time, a.end_time, a.source,
                   area.name AS area_name,
                   TIMESTAMPDIFF(MINUTE, a.start_time, a.end_time) AS dur
            FROM sevadar_attendance a
            LEFT JOIN seva_area area ON area.id = a.seva_area_id
            WHERE a.sevadar_id = :sid AND a.deleted_at IS NULL
            ORDER BY a.start_time DESC
            LIMIT :lim OFFSET :off
            """
        ),
        {"sid": sevadar_id, "lim": limit, "off": offset},
    ).all()
    return AttendanceListResponse(total=total, summary=summary, items=[_record(r) for r in rows])


@router.post(
    "/{sevadar_id}/attendance",
    status_code=201,
    dependencies=[Depends(require_permission("attendance.write"))],
)
def record_attendance(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    sevadar_id: str,
    body: AttendanceCreate,
) -> AttendanceRecord:
    """Record one attendance row for a sevadar (manual entry or QR check-in).

    ``start_time`` defaults to now. When ``seva_area_id`` is omitted we stamp the
    sevadar's current active seva area as context (best-effort, nullable).
    """
    centre = _sevadar_centre_id(db, sevadar_id)
    if centre is None:
        raise HTTPException(status_code=404, detail="Sevadar not found")
    assert_centre_access(access, centre)

    area_id = body.seva_area_id
    if area_id is None:
        arow = db.execute(
            text(
                "SELECT seva_area_id FROM seva WHERE sevadar_id = :sid "
                "AND status = 'ACTIVE' AND deleted_at IS NULL "
                "ORDER BY start_date DESC LIMIT 1"
            ),
            {"sid": sevadar_id},
        ).first()
        area_id = arow[0] if arow else None

    att = SevadarAttendance(
        sevadar_id=sevadar_id,
        seva_area_id=area_id,
        scheduled_time=body.scheduled_time,
        start_time=body.start_time or datetime.utcnow(),
        end_time=body.end_time,
        source=body.source,
        created_by=current_user.id,
    )
    db.add(att)
    db.commit()
    att_id = att.id  # capture before any lazy refresh

    row = db.execute(
        text(
            """
            SELECT a.id, a.sevadar_id, a.scheduled_time, a.start_time, a.end_time, a.source,
                   area.name AS area_name,
                   TIMESTAMPDIFF(MINUTE, a.start_time, a.end_time) AS dur
            FROM sevadar_attendance a
            LEFT JOIN seva_area area ON area.id = a.seva_area_id
            WHERE a.id = :id
            """
        ),
        {"id": att_id},
    ).first()
    return _record(row)
