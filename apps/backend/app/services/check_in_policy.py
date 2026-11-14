"""Evaluate centre check-in gates for manual and QR attendance."""

from datetime import date
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlmodel import Session

from app.core.time import centre_today
from app.models.check_in import CheckInGateRead, CheckInGateStatus, CheckInRuleType
from app.models.seva_area import MASTER_TOUR_EVENT_TYPE_CODE


def _rule_is_effective(row: Any, today: date) -> bool:
    effective_from = _as_date(row.effective_from)
    effective_to = _as_date(row.effective_to)
    return (
        bool(row.is_active)
        and (effective_from is None or effective_from <= today)
        and (effective_to is None or effective_to >= today)
    )


def _as_date(value: date | str | None) -> date | None:
    if value is None or isinstance(value, date):
        return value
    return date.fromisoformat(value)


def _certificate_gate(db: Session, sevadar_id: str, row: Any, today: date) -> CheckInGateRead:
    certificates = db.execute(
        text(
            "SELECT sc.id, sc.expiry_date, sc.waived_at, ct.requires_expiry "
            "FROM sevadar_certificate sc "
            "JOIN certificate_type ct ON ct.id = sc.certificate_type_id "
            "WHERE sc.sevadar_id = :sid AND sc.certificate_type_id = :ctid "
            "AND ct.is_active = 1 ORDER BY sc.created_at DESC"
        ),
        {"sid": sevadar_id, "ctid": row.certificate_type_id},
    ).all()

    def expiry(item: Any) -> date | None:
        return _as_date(item.expiry_date)

    if any(item.waived_at is not None for item in certificates):
        return CheckInGateRead(
            code=f"CERTIFICATE:{row.certificate_type_id}",
            label=row.certificate_type_name,
            status=CheckInGateStatus.WAIVED,
            detail="Certificate requirement explicitly waived",
        )
    if any(
        not item.requires_expiry or (expiry(item) is not None and expiry(item) >= today)
        for item in certificates
    ):
        return CheckInGateRead(
            code=f"CERTIFICATE:{row.certificate_type_id}",
            label=row.certificate_type_name,
            status=CheckInGateStatus.PASS,
            detail="Valid certificate recorded",
        )
    if any(item.requires_expiry and expiry(item) is None for item in certificates):
        return CheckInGateRead(
            code=f"CERTIFICATE:{row.certificate_type_id}",
            label=row.certificate_type_name,
            status=CheckInGateStatus.BLOCKED,
            detail="Required certificate expiry is missing. Please see the admin office.",
            blocks_check_in=True,
        )
    if any(
        item.requires_expiry and expiry(item) is not None and expiry(item) < today
        for item in certificates
    ):
        detail = "Required certificate is expired. Please see the admin office."
    else:
        detail = "Required certificate is missing. Please see the admin office."
    return CheckInGateRead(
        code=f"CERTIFICATE:{row.certificate_type_id}",
        label=row.certificate_type_name,
        status=CheckInGateStatus.BLOCKED,
        detail=detail,
        blocks_check_in=True,
    )


def _tour_gate(db: Session, sevadar_id: str, centre_id: str, today: date) -> CheckInGateRead:
    # The rule only bites while a Tour is actually on. Demanding an assignment
    # on a day with no Tour would stop every check-in at the centre, which is
    # what an operator gets the moment the policy is ticked outside a window.
    #
    # Both dates are required: a Tour missing either end has no window to be
    # inside, so it would gate every check-in with no date at which the centre
    # got them back.
    tour = db.execute(
        text(
            "SELECT e.name FROM event e "
            "JOIN event_type et ON et.id = e.event_type_id "
            "WHERE e.centre_id = :cid AND e.is_active = 1 "
            "AND et.code = :tour_event_type_code AND et.is_active = 1 "
            "AND e.start_date IS NOT NULL AND e.end_date IS NOT NULL "
            "AND e.start_date <= :today AND e.end_date >= :today "
            "LIMIT 1"
        ),
        {
            "cid": centre_id,
            "today": today,
            "tour_event_type_code": MASTER_TOUR_EVENT_TYPE_CODE,
        },
    ).first()
    if tour is None:
        return CheckInGateRead(
            code="TOUR_ASSIGNMENT",
            label="Tour assignment",
            status=CheckInGateStatus.PASS,
            detail="No Tour running today",
        )

    assignment = db.execute(
        text(
            "SELECT e.name FROM seva s "
            "JOIN event e ON e.id = s.event_id "
            "JOIN event_type et ON et.id = e.event_type_id "
            "WHERE s.sevadar_id = :sid AND e.centre_id = :cid "
            "AND s.status = 'ACTIVE' AND s.deleted_at IS NULL AND e.is_active = 1 "
            "AND et.code = :tour_event_type_code AND et.is_active = 1 "
            "AND e.start_date IS NOT NULL AND e.end_date IS NOT NULL "
            "AND e.start_date <= :today AND e.end_date >= :today "
            "AND (s.start_date IS NULL OR s.start_date <= :today) "
            "AND (s.end_date IS NULL OR s.end_date >= :today) "
            "LIMIT 1"
        ),
        {
            "sid": sevadar_id,
            "cid": centre_id,
            "today": today,
            "tour_event_type_code": MASTER_TOUR_EVENT_TYPE_CODE,
        },
    ).first()
    if assignment:
        return CheckInGateRead(
            code="TOUR_ASSIGNMENT",
            label="Tour assignment",
            status=CheckInGateStatus.PASS,
            detail=f"Assigned to {assignment.name}",
        )
    return CheckInGateRead(
        code="TOUR_ASSIGNMENT",
        label="Tour assignment",
        status=CheckInGateStatus.BLOCKED,
        detail=f"No active Tour assignment for {tour.name}",
        blocks_check_in=True,
    )


def _pool_seva(db: Session, sevadar_id: str, centre_id: str, today: date) -> str | None:
    row = db.execute(
        text(
            "SELECT area.name FROM seva s "
            "JOIN event e ON e.id = s.event_id "
            "JOIN seva_area area ON area.id = s.seva_area_id "
            "LEFT JOIN seva_area parent ON parent.id = area.parent_id "
            "WHERE s.sevadar_id = :sid AND e.centre_id = :cid "
            "AND s.status = 'ACTIVE' AND s.deleted_at IS NULL AND e.is_active = 1 "
            "AND (e.start_date IS NULL OR e.start_date <= :today) "
            "AND (e.end_date IS NULL OR e.end_date >= :today) "
            "AND (LOWER(area.name) LIKE '%pool%' OR LOWER(parent.name) LIKE '%pool%') "
            "ORDER BY area.name LIMIT 1"
        ),
        {"sid": sevadar_id, "cid": centre_id, "today": today},
    ).first()
    return row.name if row else None


ATTENDANCE_REGISTER_AREA = "attendance register"
ACTIVE_SEVA_CODE = "ACTIVE_SEVA"


def has_active_seva(db: Session, *, sevadar_id: str, on_day: date) -> bool:
    """True when the sevadar holds a live seva on an active event covering ``on_day``.

    Any centre's event and any area counts, except the attendance register area, which
    records presence and is not a seva.
    """
    row = db.execute(
        text(
            "SELECT 1 FROM seva s "
            "JOIN event e ON e.id = s.event_id "
            "JOIN seva_area area ON area.id = s.seva_area_id "
            "WHERE s.sevadar_id = :sid "
            "AND s.status = 'ACTIVE' AND s.deleted_at IS NULL AND e.is_active = 1 "
            "AND (e.start_date IS NULL OR e.start_date <= :day) "
            "AND (e.end_date IS NULL OR e.end_date >= :day) "
            "AND LOWER(TRIM(area.name)) <> :register "
            "LIMIT 1"
        ),
        {"sid": sevadar_id, "day": on_day, "register": ATTENDANCE_REGISTER_AREA},
    ).first()
    return row is not None


def _no_active_seva_message(db: Session, sevadar_id: str) -> str:
    row = db.execute(
        text(
            "SELECT m.first_name, m.last_name, m.preferred_name FROM sevadar s "
            "JOIN sangat m ON m.id = s.sangat_id WHERE s.id = :sid"
        ),
        {"sid": sevadar_id},
    ).first()
    full_name = " ".join(p for p in (row.first_name, row.last_name) if p).strip() if row else ""
    name = full_name or ((row.preferred_name or "").strip() if row else "") or "Unnamed sevadar"
    return (
        f"Check-in not recorded. {name} has no active seva at this centre. "
        "Please see the admin office."
    )


def _active_seva_gate(db: Session, sevadar_id: str, centre_id: str, today: date) -> CheckInGateRead:
    del centre_id
    if has_active_seva(db, sevadar_id=sevadar_id, on_day=today):
        return CheckInGateRead(
            code=ACTIVE_SEVA_CODE,
            label="Active seva",
            status=CheckInGateStatus.PASS,
            detail="Has an active seva",
        )
    return CheckInGateRead(
        code=ACTIVE_SEVA_CODE,
        label="Active seva",
        status=CheckInGateStatus.BLOCKED,
        detail=_no_active_seva_message(db, sevadar_id),
        blocks_check_in=True,
    )


def _active_seva_rule_is_on(db: Session, centre_id: str) -> bool:
    today = centre_today(db, centre_id)
    rows = db.execute(
        text(
            "SELECT is_active, effective_from, effective_to FROM check_in_rule "
            "WHERE centre_id = :cid AND rule_type = :rule_type"
        ),
        {"cid": centre_id, "rule_type": CheckInRuleType.REQUIRED_ACTIVE_SEVA.value},
    ).all()
    return any(_rule_is_effective(row, today) for row in rows)


def assert_active_seva_rule(db: Session, *, centre_id: str, sevadar_id: str, on_day: date) -> None:
    """Refuse with 409 NO_ACTIVE_SEVA when the centre rule is on and the sevadar has none."""
    if not _active_seva_rule_is_on(db, centre_id):
        return
    if has_active_seva(db, sevadar_id=sevadar_id, on_day=on_day):
        return
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={"code": "NO_ACTIVE_SEVA", "message": _no_active_seva_message(db, sevadar_id)},
    )


def evaluate_check_in_gates(
    db: Session,
    *,
    centre_id: str,
    sevadar_id: str,
    today: date | None = None,
    include_active_seva: bool = True,
) -> tuple[list[CheckInGateRead], str | None]:
    """Return all configured gate results and any current Pool-seva label."""
    effective_today = today or centre_today(db, centre_id)
    rules = db.execute(
        text(
            "SELECT r.rule_type, r.certificate_type_id, r.is_active, "
            "r.effective_from, r.effective_to, ct.name certificate_type_name "
            "FROM check_in_rule r "
            "LEFT JOIN certificate_type ct ON ct.id = r.certificate_type_id "
            "WHERE r.centre_id = :cid ORDER BY r.rule_type, ct.name"
        ),
        {"cid": centre_id},
    ).all()
    gates: list[CheckInGateRead] = []
    for row in rules:
        if not _rule_is_effective(row, effective_today):
            continue
        if row.rule_type == CheckInRuleType.REQUIRED_CERTIFICATE:
            gates.append(_certificate_gate(db, sevadar_id, row, effective_today))
        elif row.rule_type == CheckInRuleType.REQUIRED_TOUR_ASSIGNMENT:
            gates.append(_tour_gate(db, sevadar_id, centre_id, effective_today))
        elif row.rule_type == CheckInRuleType.REQUIRED_ACTIVE_SEVA and include_active_seva:
            gates.append(_active_seva_gate(db, sevadar_id, centre_id, effective_today))
    if not gates:
        gates.append(
            CheckInGateRead(
                code="CENTRE_POLICY",
                label="Centre policy",
                status=CheckInGateStatus.INFO,
                detail="No additional check-in gates configured",
            )
        )
    return gates, _pool_seva(db, sevadar_id, centre_id, effective_today)


def assert_check_in_allowed(
    db: Session, *, centre_id: str, sevadar_id: str, include_active_seva: bool = True
) -> list[CheckInGateRead]:
    """Raise when a gate blocks. Manual entries pass ``include_active_seva=False``
    and check the day they record through ``assert_active_seva_rule`` instead."""
    gates, _ = evaluate_check_in_gates(
        db, centre_id=centre_id, sevadar_id=sevadar_id, include_active_seva=include_active_seva
    )
    blocked = [gate for gate in gates if gate.blocks_check_in]
    for gate in blocked:
        if gate.code == ACTIVE_SEVA_CODE:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "NO_ACTIVE_SEVA", "message": gate.detail},
            )
    if blocked:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "CHECK_IN_BLOCKED",
                "message": "Check-in gates are not satisfied",
                "gates": [gate.model_dump(mode="json") for gate in blocked],
            },
        )
    return gates
