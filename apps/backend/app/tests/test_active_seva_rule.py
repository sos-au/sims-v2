"""Centre rule: active seva needed to record attendance."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi import HTTPException
from sqlmodel import Session, select

from app.models.attendance import SevadarAttendance
from app.models.centre import Centre
from app.models.check_in import CheckInGateStatus, CheckInRule, CheckInRuleType, CheckInRuleUpsert
from app.models.role_enum import permission_id as pid
from app.models.sangat import Sangat
from app.models.seva import Seva, SevaStatus
from app.models.seva_area import Event, EventType, SevaArea
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import RolePermission, User, UserCentreRole
from app.services.check_in_policy import (
    assert_active_seva_rule,
    evaluate_check_in_gates,
    has_active_seva,
)
from app.services.qr_credentials import issue_qr_credential

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]
API = "/api/v1"
MELBOURNE = ZoneInfo("Australia/Melbourne")
MESSAGE = (
    "Check-in not recorded. Asha Test has no active seva at this centre. "
    "Please see the admin office."
)


def _today() -> date:
    return datetime.now(MELBOURNE).date()


def _world(session: Session, code: str = "ASV") -> tuple[Centre, Sevadar]:
    centre = Centre(name=f"Centre {code}", code=code, timezone="Australia/Melbourne")
    session.add(centre)
    session.flush()
    sangat = Sangat(centre_id=centre.id, first_name="Asha", last_name="Test")
    session.add(sangat)
    session.flush()
    sevadar = Sevadar(sangat_id=sangat.id, status=SevadarStatus.ACTIVE)
    session.add(sevadar)
    session.commit()
    session.refresh(sevadar)
    return centre, sevadar


def _rule(session: Session, centre: Centre, *, active: bool = True) -> None:
    session.add(
        CheckInRule(
            centre_id=centre.id,
            rule_type=CheckInRuleType.REQUIRED_ACTIVE_SEVA,
            is_active=active,
        )
    )
    session.commit()


def _seva(
    session: Session,
    centre: Centre,
    sevadar: Sevadar,
    *,
    area_name: str = "Kitchen",
    start: date | None = None,
    end: date | None = None,
    event_active: bool = True,
    status: SevaStatus = SevaStatus.ACTIVE,
    event_centre: Centre | None = None,
) -> Seva:
    event_type = session.exec(select(EventType).where(EventType.code == "asv_type")).first()
    if event_type is None:
        event_type = EventType(code="asv_type", name="Test type")
        session.add(event_type)
        session.flush()
    count = len(session.exec(select(SevaArea)).all())
    area = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event_type.id,
        name=area_name,
        code=f"asv-{count}",
        depth=0,
    )
    event = Event(
        centre_id=(event_centre or centre).id,
        event_type_id=event_type.id,
        name="Test event",
        start_date=start,
        end_date=end,
        is_active=event_active,
    )
    session.add_all([area, event])
    session.flush()
    seva = Seva(sevadar_id=sevadar.id, event_id=event.id, seva_area_id=area.id, status=status)
    session.add(seva)
    session.commit()
    return seva


def _operator(session: Session, centre: Centre, codes: set[str]) -> User:
    role = RoleModel(name="asv-role", label="asv", owner_centre_id=centre.id)
    user = User(username="asv-op", email="asv-op@sims.org.au")
    session.add_all([role, user])
    session.commit()
    for code in codes:
        session.add(RolePermission(role_id=role.id, permission_id=pid(code)))
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre.id))
    session.commit()
    return user


def _local(day: date, hour: int) -> str:
    return datetime(day.year, day.month, day.day, hour).isoformat()


def _rows(session: Session, sevadar: Sevadar) -> list[SevadarAttendance]:
    return list(
        session.exec(select(SevadarAttendance).where(SevadarAttendance.sevadar_id == sevadar.id))
    )


def _qr(client, session: Session, centre: Centre, sevadar: Sevadar, user: User):
    issued = issue_qr_credential(
        session, sevadar_id=sevadar.id, centre_id=centre.id, actor_id=user.id
    )
    session.commit()
    return client.post(
        f"{API}/qr-credentials/check-in", json={"token": issued.token, "centre_id": centre.id}
    )


def test_has_active_seva_uses_event_window_and_any_area(session: Session) -> None:
    centre, sevadar = _world(session)
    other_centre, _ = _world(session, "ASV2")
    today = _today()
    assert has_active_seva(session, sevadar_id=sevadar.id, on_day=today) is False
    _seva(session, centre, sevadar, area_name="Pool seva", event_centre=other_centre)
    assert has_active_seva(session, sevadar_id=sevadar.id, on_day=today) is True


@pytest.mark.parametrize(
    "kwargs",
    [
        {"event_active": False},
        {"status": SevaStatus.INACTIVE},
        {"start_offset": 1},
        {"end_offset": -1},
    ],
)
def test_has_active_seva_rejects_inactive_or_out_of_window(session: Session, kwargs) -> None:
    kwargs = dict(kwargs)
    if "start_offset" in kwargs:
        kwargs["start"] = _today() + timedelta(days=kwargs.pop("start_offset"))
    if "end_offset" in kwargs:
        kwargs["end"] = _today() + timedelta(days=kwargs.pop("end_offset"))
    centre, sevadar = _world(session)
    _seva(session, centre, sevadar, **kwargs)
    assert has_active_seva(session, sevadar_id=sevadar.id, on_day=_today()) is False


def test_has_active_seva_ignores_deleted_seva(session: Session) -> None:
    centre, sevadar = _world(session)
    seva = _seva(session, centre, sevadar)
    seva.deleted_at = datetime.now()
    session.add(seva)
    session.commit()
    assert has_active_seva(session, sevadar_id=sevadar.id, on_day=_today()) is False


@pytest.mark.parametrize(
    "name", ["Attendance Register", " attendance register ", "ATTENDANCE REGISTER"]
)
def test_attendance_register_area_never_counts(session: Session, name: str) -> None:
    centre, sevadar = _world(session)
    _seva(session, centre, sevadar, area_name=name)
    assert has_active_seva(session, sevadar_id=sevadar.id, on_day=_today()) is False


def test_gate_and_assert_follow_the_rule(session: Session) -> None:
    centre, sevadar = _world(session)
    day = _today()
    assert_active_seva_rule(session, centre_id=centre.id, sevadar_id=sevadar.id, on_day=day)
    _rule(session, centre, active=False)
    assert_active_seva_rule(session, centre_id=centre.id, sevadar_id=sevadar.id, on_day=day)
    rule = session.exec(select(CheckInRule)).one()
    rule.is_active = True
    session.add(rule)
    session.commit()
    gates, _ = evaluate_check_in_gates(session, centre_id=centre.id, sevadar_id=sevadar.id)
    assert gates[0].code == "ACTIVE_SEVA"
    assert gates[0].label == "Active seva"
    assert gates[0].status == CheckInGateStatus.BLOCKED
    assert gates[0].blocks_check_in is True
    assert gates[0].detail == MESSAGE
    with pytest.raises(HTTPException) as caught:
        assert_active_seva_rule(session, centre_id=centre.id, sevadar_id=sevadar.id, on_day=day)
    assert caught.value.status_code == 409
    assert caught.value.detail == {"code": "NO_ACTIVE_SEVA", "message": MESSAGE}
    _seva(session, centre, sevadar)
    assert_active_seva_rule(session, centre_id=centre.id, sevadar_id=sevadar.id, on_day=day)
    gates, _ = evaluate_check_in_gates(session, centre_id=centre.id, sevadar_id=sevadar.id)
    assert gates[0].status == CheckInGateStatus.PASS


def test_rule_schema_rejects_certificate_id() -> None:
    with pytest.raises(ValueError):
        CheckInRuleUpsert(
            centre_id="c", rule_type=CheckInRuleType.REQUIRED_ACTIVE_SEVA, certificate_type_id="x"
        )


def test_qr_check_in_refused_and_writes_nothing(authz_client, session: Session) -> None:
    centre, sevadar = _world(session)
    _rule(session, centre)
    user = _operator(session, centre, {"attendance.qr", "attendance.read"})
    authz_client.set_user(user)

    response = _qr(authz_client, session, centre, sevadar, user)

    assert response.status_code == 409, response.text
    assert response.json()["detail"] == {"code": "NO_ACTIVE_SEVA", "message": MESSAGE}
    assert _rows(session, sevadar) == []


def test_qr_check_in_works_with_rule_off_or_active_seva(authz_client, session: Session) -> None:
    centre, sevadar = _world(session)
    user = _operator(session, centre, {"attendance.qr", "attendance.read"})
    authz_client.set_user(user)
    assert _qr(authz_client, session, centre, sevadar, user).status_code == 201


def test_qr_check_in_works_with_active_seva(authz_client, session: Session) -> None:
    centre, sevadar = _world(session)
    _rule(session, centre)
    _seva(session, centre, sevadar, area_name="Pool seva")
    user = _operator(session, centre, {"attendance.qr", "attendance.read"})
    authz_client.set_user(user)
    assert _qr(authz_client, session, centre, sevadar, user).status_code == 201


def test_qr_preview_reports_blocked_gate(authz_client, session: Session) -> None:
    centre, sevadar = _world(session)
    _rule(session, centre)
    user = _operator(session, centre, {"attendance.qr", "attendance.read"})
    authz_client.set_user(user)
    issued = issue_qr_credential(
        session, sevadar_id=sevadar.id, centre_id=centre.id, actor_id=user.id
    )
    session.commit()
    body = authz_client.post(f"{API}/qr-credentials/preview", json={"token": issued.token}).json()
    assert body["can_check_in"] is False
    assert body["gates"][0]["detail"] == MESSAGE


def test_imports_never_consult_the_rule() -> None:
    from pathlib import Path

    import app.services.attendance_reconciliation as reconciliation

    source = Path(reconciliation.__file__).read_text(encoding="utf-8")
    assert "check_in_policy" not in source
