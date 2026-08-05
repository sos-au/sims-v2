"""Induction + WWCC compliance report (Spec 10)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import Sangat
from app.models.sevadar import CertificateType, Sevadar, SevadarCertificate, SevdarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.compliance_report import WWCC_CERTIFICATE_CODE

API = "/api/v1/reports/compliance"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _make_centre(session: Session, code: str = "MEL") -> Centre:
    centre = Centre(name=f"Centre {code}", code=code, state="VIC")
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _make_user(session: Session, username: str = "compliance-admin") -> User:
    user = User(username=username, email=f"{username}@sims.org.au")
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _assign(session: Session, user: User, centre_id: str, role: Role = Role.CENTRE_ADMIN) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def _make_sevadar(
    session: Session,
    centre_id: str,
    first_name: str,
    *,
    induction_completed: bool = False,
    induction_completed_at: date | None = None,
) -> Sevadar:
    sangat = Sangat(centre_id=centre_id, first_name=first_name, last_name="Test")
    session.add(sangat)
    session.flush()
    sd = Sevadar(
        sangat_id=sangat.id,
        status=SevdarStatus.ACTIVE,
        induction_completed=induction_completed,
        induction_completed_at=induction_completed_at,
    )
    session.add(sd)
    session.commit()
    session.refresh(sd)
    return sd


def test_compliance_report_induction_and_wwcc(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    today = date.today()
    incomplete = _make_sevadar(session, centre.id, "Incomplete")
    complete = _make_sevadar(
        session,
        centre.id,
        "Complete",
        induction_completed=True,
        induction_completed_at=today - timedelta(days=10),
    )
    expired_sd = _make_sevadar(
        session,
        centre.id,
        "Expired",
        induction_completed=True,
        induction_completed_at=today,
    )
    expiring_sd = _make_sevadar(session, centre.id, "Expiring", induction_completed=True)
    missing_sd = _make_sevadar(session, centre.id, "Missing", induction_completed=True)

    wwcc = CertificateType(
        centre_id=centre.id,
        name="Working With Children Certificate",
        code=WWCC_CERTIFICATE_CODE,
        requires_expiry=True,
        show_on_report=True,
    )
    session.add(wwcc)
    session.flush()
    session.add(
        SevadarCertificate(
            sevadar_id=expired_sd.id,
            certificate_type_id=wwcc.id,
            expiry_date=today - timedelta(days=5),
        )
    )
    session.add(
        SevadarCertificate(
            sevadar_id=expiring_sd.id,
            certificate_type_id=wwcc.id,
            expiry_date=today + timedelta(days=7),
        )
    )
    session.add(
        SevadarCertificate(
            sevadar_id=complete.id,
            certificate_type_id=wwcc.id,
            expiry_date=today + timedelta(days=120),
        )
    )
    session.commit()

    response = authz_client.get(
        API,
        params={"centre_id": centre.id, "lead_days": 30},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    summary = body["summary"]
    assert summary["certificate_code"] == "WWCC"
    assert summary["induction_incomplete"] >= 1
    assert summary["certificate_expired"] == 1
    assert summary["certificate_expiring"] == 1
    assert summary["certificate_valid"] == 1
    assert summary["certificate_missing"] >= 2  # incomplete + missing (+ maybe others)

    induction_by_name = {r["first_name"]: r["status"] for r in body["induction_rows"]}
    assert induction_by_name["Incomplete"] == "INCOMPLETE"
    assert induction_by_name["Complete"] == "COMPLETE"

    cert_by_name = {r["first_name"]: r["status"] for r in body["certificate_rows"]}
    assert cert_by_name["Expired"] == "EXPIRED"
    assert cert_by_name["Expiring"] == "EXPIRING"
    assert cert_by_name["Complete"] == "VALID"
    assert cert_by_name["Missing"] == "MISSING"

    # unused vars silence
    assert incomplete.id and missing_sd.id

    summary_only = authz_client.get(
        f"{API}/summary",
        params={"centre_id": centre.id},
    )
    assert summary_only.status_code == 200, summary_only.text
    assert summary_only.json()["certificate_expired"] == 1


def test_compliance_report_requires_permission(authz_client, session: Session) -> None:
    centre = _make_centre(session, "SYD")
    user = _make_user(session, "viewer-only")
    _assign(session, user, centre.id, Role.VIEWER)
    authz_client.set_user(user)

    # VIEWER has reports.compliance.read via READ_PERMISSIONS
    ok = authz_client.get(API, params={"centre_id": centre.id})
    assert ok.status_code == 200, ok.text

    denied = authz_client.get(f"{API}/export", params={"centre_id": centre.id})
    assert denied.status_code in {401, 403}
