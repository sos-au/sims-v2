"""Plan 07 certificate-gate outcome and waiver coverage."""

from datetime import date, timedelta

import pytest
from sqlmodel import Session

from app.core.time import utc_now
from app.models.centre import Centre
from app.models.check_in import CheckInGateStatus, CheckInRule, CheckInRuleType
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import CertificateType, Sevadar, SevadarCertificate, SevadarStatus
from app.services.check_in_policy import evaluate_check_in_gates

pytestmark = pytest.mark.unit


def test_requires_expiry_has_pending_expired_and_waived_outcomes(session: Session) -> None:
    centre = Centre(name="Gate Centre", code="GATE-P")
    session.add(centre)
    session.flush()
    sangat = Sangat(
        centre_id=centre.id, first_name="Gate", last_name="Person", gender=GenderEnum.FEMALE
    )
    session.add(sangat)
    session.flush()
    sevadar = Sevadar(sangat_id=sangat.id, status=SevadarStatus.ACTIVE)
    certificate_type = CertificateType(
        centre_id=centre.id,
        name="Working With Children",
        code="WWCC-GATE",
        requires_expiry=True,
    )
    session.add_all([sevadar, certificate_type])
    session.flush()
    session.add(
        CheckInRule(
            centre_id=centre.id,
            rule_type=CheckInRuleType.REQUIRED_CERTIFICATE,
            certificate_type_id=certificate_type.id,
        )
    )
    session.commit()

    gates, _ = evaluate_check_in_gates(session, centre_id=centre.id, sevadar_id=sevadar.id)
    assert gates[0].status == CheckInGateStatus.BLOCKED
    assert "missing" in gates[0].detail

    certificate = SevadarCertificate(
        sevadar_id=sevadar.id,
        certificate_type_id=certificate_type.id,
    )
    session.add(certificate)
    session.commit()
    gates, _ = evaluate_check_in_gates(session, centre_id=centre.id, sevadar_id=sevadar.id)
    assert gates[0].status == CheckInGateStatus.BLOCKED
    assert "admin office" in gates[0].detail

    certificate.expiry_date = date.today() - timedelta(days=1)
    session.add(certificate)
    session.commit()
    gates, _ = evaluate_check_in_gates(session, centre_id=centre.id, sevadar_id=sevadar.id)
    assert gates[0].status == CheckInGateStatus.BLOCKED
    assert "expired" in gates[0].detail
    assert "admin office" in gates[0].detail

    certificate.waived_at = utc_now()
    certificate.waiver_note = "Approved exception"
    session.add(certificate)
    session.commit()
    gates, _ = evaluate_check_in_gates(session, centre_id=centre.id, sevadar_id=sevadar.id)
    assert gates[0].status == CheckInGateStatus.WAIVED
    assert gates[0].blocks_check_in is False
