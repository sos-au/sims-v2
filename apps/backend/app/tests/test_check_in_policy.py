"""Check-in gate evaluation and centre policy validation."""

from datetime import date, timedelta

import pytest
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.check_in import CheckInGateStatus, CheckInRule, CheckInRuleType, CheckInRuleUpsert
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.seva import Seva
from app.models.seva_area import (
    MASTER_TOUR_EVENT_TYPE_CODE,
    Event,
    EventType,
    SevaArea,
)
from app.models.sevadar import (
    CertificateReviewStatus,
    CertificateType,
    Sevadar,
    SevadarCertificate,
    SevadarStatus,
)
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.check_in_policy import evaluate_check_in_gates
from app.services.qr_credentials import issue_qr_credential

pytestmark = pytest.mark.unit


def _sevadar(session: Session, code: str) -> tuple[Centre, Sevadar]:
    centre = Centre(name=f"Centre {code}", code=code)
    session.add(centre)
    session.flush()
    sangat = Sangat(
        centre_id=centre.id, first_name="Test", last_name="Sevadar", gender=GenderEnum.FEMALE
    )
    session.add(sangat)
    session.flush()
    sevadar = Sevadar(sangat_id=sangat.id, status=SevadarStatus.ACTIVE)
    session.add(sevadar)
    session.commit()
    session.refresh(sevadar)
    return centre, sevadar


def test_certificate_gate_blocks_until_valid_certificate_exists(session: Session) -> None:
    centre, sevadar = _sevadar(session, "GATE-CERT")
    certificate_type = CertificateType(
        centre_id=centre.id,
        name="Working with Children",
        code="WWCC",
    )
    session.add(certificate_type)
    session.add(
        CheckInRule(
            centre_id=centre.id,
            rule_type=CheckInRuleType.REQUIRED_CERTIFICATE,
            certificate_type_id=certificate_type.id,
        )
    )
    session.commit()

    gates, _ = evaluate_check_in_gates(
        session, centre_id=centre.id, sevadar_id=sevadar.id, today=date.today()
    )
    assert gates[0].status == CheckInGateStatus.BLOCKED
    assert gates[0].blocks_check_in is True
    assert "admin office" in gates[0].detail

    session.add(
        SevadarCertificate(
            sevadar_id=sevadar.id,
            certificate_type_id=certificate_type.id,
            expiry_date=date.today() + timedelta(days=1),
            review_status=CertificateReviewStatus.NOT_SIGHTED,
        )
    )
    session.commit()
    gates, _ = evaluate_check_in_gates(
        session, centre_id=centre.id, sevadar_id=sevadar.id, today=date.today()
    )
    assert gates[0].status == CheckInGateStatus.PASS


def test_tour_gate_requires_active_current_assignment(session: Session) -> None:
    centre, sevadar = _sevadar(session, "GATE-TOUR")
    event_type = EventType(code=MASTER_TOUR_EVENT_TYPE_CODE, name="Tour")
    area = SevaArea(
        parent_centre_id=centre.id,
        event_type=event_type,
        name="Tour seva",
        code="GATE-TOUR-AREA",
        depth=0,
    )
    event = Event(
        centre_id=centre.id,
        event_type=event_type,
        name="Current Tour",
        start_date=date.today(),
        end_date=date.today(),
    )
    session.add_all([event_type, area, event])
    session.add(
        CheckInRule(
            centre_id=centre.id,
            rule_type=CheckInRuleType.REQUIRED_TOUR_ASSIGNMENT,
        )
    )
    session.commit()

    gates, _ = evaluate_check_in_gates(
        session, centre_id=centre.id, sevadar_id=sevadar.id, today=date.today()
    )
    assert gates[0].status == CheckInGateStatus.BLOCKED

    session.add(
        Seva(
            sevadar_id=sevadar.id,
            event_id=event.id,
            seva_area_id=area.id,
        )
    )
    session.commit()
    gates, _ = evaluate_check_in_gates(
        session, centre_id=centre.id, sevadar_id=sevadar.id, today=date.today()
    )
    assert gates[0].status == CheckInGateStatus.PASS
    assert "Current Tour" in gates[0].detail


def test_tour_gate_passes_when_no_tour_covers_today(session: Session) -> None:
    """The rule only bites while a Tour is on.

    Requiring an assignment on a day with no Tour would stop every check-in at
    the centre, which is what an operator sees the moment the policy is ticked
    outside a Tour window.
    """
    centre, sevadar = _sevadar(session, "GATE-NOTOUR")
    session.add(
        CheckInRule(
            centre_id=centre.id,
            rule_type=CheckInRuleType.REQUIRED_TOUR_ASSIGNMENT,
        )
    )
    session.commit()

    gates, _ = evaluate_check_in_gates(
        session, centre_id=centre.id, sevadar_id=sevadar.id, today=date.today()
    )
    assert gates[0].status == CheckInGateStatus.PASS
    assert gates[0].blocks_check_in is False


def test_tour_gate_passes_the_day_after_a_tour_ends(session: Session) -> None:
    """A finished Tour must release the gate, not keep blocking."""
    centre, sevadar = _sevadar(session, "GATE-ENDED")
    event_type = EventType(code=MASTER_TOUR_EVENT_TYPE_CODE, name="Tour")
    event = Event(
        centre_id=centre.id,
        event_type=event_type,
        name="Yesterday Tour",
        start_date=date.today() - timedelta(days=1),
        end_date=date.today() - timedelta(days=1),
    )
    session.add_all([event_type, event])
    session.add(
        CheckInRule(
            centre_id=centre.id,
            rule_type=CheckInRuleType.REQUIRED_TOUR_ASSIGNMENT,
        )
    )
    session.commit()

    gates, _ = evaluate_check_in_gates(
        session, centre_id=centre.id, sevadar_id=sevadar.id, today=date.today()
    )
    assert gates[0].status == CheckInGateStatus.PASS
    assert gates[0].blocks_check_in is False


def test_tour_gate_blocks_on_the_last_day_of_a_tour(session: Session) -> None:
    """End date is inclusive, so the final day still demands an assignment."""
    centre, sevadar = _sevadar(session, "GATE-LASTDAY")
    event_type = EventType(code=MASTER_TOUR_EVENT_TYPE_CODE, name="Tour")
    event = Event(
        centre_id=centre.id,
        event_type=event_type,
        name="Ending Tour",
        start_date=date.today() - timedelta(days=3),
        end_date=date.today(),
    )
    session.add_all([event_type, event])
    session.add(
        CheckInRule(
            centre_id=centre.id,
            rule_type=CheckInRuleType.REQUIRED_TOUR_ASSIGNMENT,
        )
    )
    session.commit()

    gates, _ = evaluate_check_in_gates(
        session, centre_id=centre.id, sevadar_id=sevadar.id, today=date.today()
    )
    assert gates[0].status == CheckInGateStatus.BLOCKED
    assert gates[0].blocks_check_in is True


@pytest.mark.parametrize(
    ("code", "has_start", "has_end"),
    [("NOSTART", False, True), ("NOEND", True, False), ("NEITHER", False, False)],
)
def test_tour_gate_ignores_a_tour_without_both_dates(
    session: Session, code: str, has_start: bool, has_end: bool
) -> None:
    """A Tour without a closed window cannot gate anything.

    An open-ended Tour would gate every check-in for good, with no date at
    which the centre got its check-ins back.
    """
    centre, sevadar = _sevadar(session, f"GATE-{code}")
    event_type = EventType(code=MASTER_TOUR_EVENT_TYPE_CODE, name="Tour")
    session.add_all(
        [
            event_type,
            Event(
                centre_id=centre.id,
                event_type=event_type,
                name="Undated Tour",
                start_date=date.today() if has_start else None,
                end_date=date.today() if has_end else None,
            ),
        ]
    )
    session.add(
        CheckInRule(
            centre_id=centre.id,
            rule_type=CheckInRuleType.REQUIRED_TOUR_ASSIGNMENT,
        )
    )
    session.commit()

    gates, _ = evaluate_check_in_gates(
        session, centre_id=centre.id, sevadar_id=sevadar.id, today=date.today()
    )
    assert gates[0].status == CheckInGateStatus.PASS
    assert gates[0].blocks_check_in is False


def test_tour_gate_ignores_an_undated_tour_even_with_an_assignment(
    session: Session,
) -> None:
    """The dated Tour decides the gate, not an undated one standing beside it."""
    centre, sevadar = _sevadar(session, "GATE-OPEN-ASSIGNED")
    event_type = EventType(code=MASTER_TOUR_EVENT_TYPE_CODE, name="Tour")
    area = SevaArea(
        parent_centre_id=centre.id,
        event_type=event_type,
        name="Tour seva",
        code="GATE-OPEN-AREA",
        depth=0,
    )
    undated = Event(
        centre_id=centre.id,
        event_type=event_type,
        name="Undated Tour",
        start_date=date.today(),
        end_date=None,
    )
    session.add_all([event_type, area, undated])
    session.add(
        CheckInRule(
            centre_id=centre.id,
            rule_type=CheckInRuleType.REQUIRED_TOUR_ASSIGNMENT,
        )
    )
    session.commit()
    session.add(Seva(sevadar_id=sevadar.id, event_id=undated.id, seva_area_id=area.id))
    session.commit()

    gates, _ = evaluate_check_in_gates(
        session, centre_id=centre.id, sevadar_id=sevadar.id, today=date.today()
    )
    assert gates[0].status == CheckInGateStatus.PASS
    assert gates[0].detail == "No Tour running today"


def test_tour_gate_ignores_a_tour_at_another_centre(session: Session) -> None:
    """A Tour elsewhere must not start gating this centre's check-ins."""
    centre, sevadar = _sevadar(session, "GATE-HERE")
    other = Centre(name="Centre GATE-THERE", code="GATE-THERE")
    session.add(other)
    session.flush()
    event_type = EventType(code=MASTER_TOUR_EVENT_TYPE_CODE, name="Tour")
    session.add_all(
        [
            event_type,
            Event(
                centre_id=other.id,
                event_type=event_type,
                name="Elsewhere Tour",
                start_date=date.today(),
                end_date=date.today(),
            ),
        ]
    )
    session.add(
        CheckInRule(
            centre_id=centre.id,
            rule_type=CheckInRuleType.REQUIRED_TOUR_ASSIGNMENT,
        )
    )
    session.commit()

    gates, _ = evaluate_check_in_gates(
        session, centre_id=centre.id, sevadar_id=sevadar.id, today=date.today()
    )
    assert gates[0].status == CheckInGateStatus.PASS


def test_inactive_or_out_of_window_rules_do_not_block(session: Session) -> None:
    centre, sevadar = _sevadar(session, "GATE-OFF")
    session.add(
        CheckInRule(
            centre_id=centre.id,
            rule_type=CheckInRuleType.REQUIRED_TOUR_ASSIGNMENT,
            effective_from=date.today() + timedelta(days=1),
        )
    )
    session.commit()

    gates, _ = evaluate_check_in_gates(
        session, centre_id=centre.id, sevadar_id=sevadar.id, today=date.today()
    )
    assert gates[0].status == CheckInGateStatus.INFO
    assert gates[0].blocks_check_in is False


def test_rule_schema_requires_certificate_reference() -> None:
    with pytest.raises(ValueError, match="certificate_type_id is required"):
        CheckInRuleUpsert(
            centre_id="centre",
            rule_type=CheckInRuleType.REQUIRED_CERTIFICATE,
        )


def test_centre_admin_can_configure_check_in_policy(authz_client, session: Session) -> None:
    centre, sevadar = _sevadar(session, "GATE-API")
    # A Tour has to be running for the rule to bite, so the blocked check-in
    # below exercises the policy rather than the no-Tour shortcut.
    #
    # The window spans a day either side because this route resolves the date
    # through the centre's timezone, not the runner's. A single-day Tour on
    # date.today() passes in Australian daylight and fails from mid-afternoon
    # UTC, when the centre is already on the following day.
    event_type = EventType(code=MASTER_TOUR_EVENT_TYPE_CODE, name="Tour")
    session.add_all(
        [
            event_type,
            Event(
                centre_id=centre.id,
                event_type=event_type,
                name="Policy Tour",
                start_date=date.today() - timedelta(days=1),
                end_date=date.today() + timedelta(days=1),
            ),
        ]
    )
    user = User(username="gate-admin", email="gate-admin@sims.org.au")
    session.add(user)
    session.flush()
    role = session.exec(select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre.id))
    session.commit()
    authz_client.set_user(user)

    response = authz_client.put(
        "/api/v1/check-in-rules",
        json={
            "centre_id": centre.id,
            "rule_type": "REQUIRED_TOUR_ASSIGNMENT",
            "is_active": True,
            "certificate_type_id": None,
            "effective_from": None,
            "effective_to": None,
        },
    )
    assert response.status_code == 200, response.text
    listed = authz_client.get("/api/v1/check-in-rules", params={"centre_id": centre.id})
    assert listed.status_code == 200, listed.text
    assert listed.json()[0]["rule_type"] == "REQUIRED_TOUR_ASSIGNMENT"

    manual = authz_client.post(f"/api/v1/sevadars/{sevadar.id}/attendance", json={})
    assert manual.status_code == 422, manual.text
    assert manual.json()["detail"]["code"] == "CHECK_IN_BLOCKED"

    issued = issue_qr_credential(
        session,
        sevadar_id=sevadar.id,
        centre_id=centre.id,
        actor_id=user.id,
    )
    session.commit()
    qr = authz_client.post(
        "/api/v1/qr-credentials/check-in",
        json={"token": issued.token, "centre_id": centre.id},
    )
    assert qr.status_code == 422, qr.text
    assert qr.json()["detail"]["code"] == "CHECK_IN_BLOCKED"
