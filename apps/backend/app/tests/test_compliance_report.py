"""Induction + WWCC compliance report (Spec 10)."""

from __future__ import annotations

import csv
import hashlib
import io
import json
from datetime import date, timedelta

import pytest
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import CertificateType, Sevadar, SevadarCertificate, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.tests.export_assertions import assert_no_uuid_in_download, assert_plain_words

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
    card_id: str | None = None,
) -> Sevadar:
    sangat = Sangat(
        centre_id=centre_id, first_name=first_name, last_name="Test", gender=GenderEnum.FEMALE
    )
    session.add(sangat)
    session.flush()
    sd = Sevadar(
        sangat_id=sangat.id,
        status=SevadarStatus.ACTIVE,
        induction_completed=induction_completed,
        induction_completed_at=induction_completed_at,
        card_id=card_id,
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
        code="WWCC",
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
        params={
            "centre_id": centre.id,
            "certificate_type_id": wwcc.id,
            "lead_days": 30,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    summary = body["summary"]
    assert summary["certificate_type_id"] == wwcc.id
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
    assert {row["centre_id"] for row in body["induction_rows"]} == {centre.id}
    assert {row["centre_id"] for row in body["certificate_rows"]} == {centre.id}

    # unused vars silence
    assert incomplete.id and missing_sd.id

    summary_only = authz_client.get(
        f"{API}/summary",
        params={"centre_id": centre.id, "certificate_type_id": wwcc.id},
    )
    assert summary_only.status_code == 200, summary_only.text
    assert summary_only.json()["certificate_expired"] == 1


def test_compliance_report_filters_by_certificate_type_id(authz_client, session: Session) -> None:
    centre = _make_centre(session, "BNE")
    user = _make_user(session, "compliance-multi-cert")
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    today = date.today()
    sevadar = _make_sevadar(session, centre.id, "Driver", induction_completed=True)

    wwcc = CertificateType(
        centre_id=centre.id,
        name="Working With Children",
        code="WWCC",
        requires_expiry=True,
    )
    driver = CertificateType(
        centre_id=centre.id,
        name="Drivers Licence",
        code="DRIVER",
        requires_expiry=True,
    )
    session.add_all([wwcc, driver])
    session.flush()
    session.add(
        SevadarCertificate(
            sevadar_id=sevadar.id,
            certificate_type_id=wwcc.id,
            expiry_date=today + timedelta(days=90),
        )
    )
    session.add(
        SevadarCertificate(
            sevadar_id=sevadar.id,
            certificate_type_id=driver.id,
            expiry_date=today - timedelta(days=1),
        )
    )
    session.commit()

    driver_report = authz_client.get(
        API, params={"centre_id": centre.id, "certificate_type_id": driver.id}
    )
    assert driver_report.status_code == 200, driver_report.text
    driver_body = driver_report.json()
    assert driver_body["summary"]["certificate_type_id"] == driver.id
    assert driver_body["summary"]["certificate_expired"] == 1
    assert len(driver_body["certificate_rows"]) == 1
    assert driver_body["certificate_rows"][0]["status"] == "EXPIRED"

    wwcc_report = authz_client.get(
        API, params={"centre_id": centre.id, "certificate_type_id": wwcc.id}
    )
    assert wwcc_report.status_code == 200, wwcc_report.text
    assert wwcc_report.json()["summary"]["certificate_valid"] == 1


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


def test_compliance_filters_apply_before_limit_and_ignore_deleted_sevadars(
    authz_client, session: Session
) -> None:
    centre = _make_centre(session, "ADL")
    user = _make_user(session, "compliance-filter")
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    incomplete = _make_sevadar(session, centre.id, "AIncomplete")
    completed = _make_sevadar(
        session,
        centre.id,
        "ZComplete",
        induction_completed=True,
        induction_completed_at=date.today(),
    )
    deleted = _make_sevadar(session, centre.id, "Deleted")
    deleted.status = SevadarStatus.CANCELLED
    session.add(deleted)

    certificate_type = CertificateType(
        centre_id=centre.id,
        name="Working With Children Certificate",
        code="WWCC",
        requires_expiry=True,
        show_on_report=True,
    )
    session.add(certificate_type)
    session.flush()
    session.add_all(
        [
            SevadarCertificate(
                sevadar_id=completed.id,
                certificate_type_id=certificate_type.id,
                expiry_date=date.today() + timedelta(days=365),
            ),
            SevadarCertificate(
                sevadar_id=incomplete.id,
                certificate_type_id=certificate_type.id,
                expiry_date=date.today() - timedelta(days=1),
            ),
        ]
    )
    session.commit()

    induction = authz_client.get(
        API,
        params={
            "centre_id": centre.id,
            "induction_status": "COMPLETE",
            "limit": 1,
        },
    )
    assert induction.status_code == 200, induction.text
    assert [row["first_name"] for row in induction.json()["induction_rows"]] == ["ZComplete"]
    assert induction.json()["summary"]["induction_incomplete"] == 1
    assert induction.json()["certificate_rows"] == []
    assert induction.json()["summary"]["certificate_missing"] == 0

    expired = authz_client.get(
        API,
        params={
            "centre_id": centre.id,
            "certificate_type_id": certificate_type.id,
            "certificate_status": "EXPIRED",
            "limit": 1,
        },
    )
    assert expired.status_code == 200, expired.text
    assert [row["first_name"] for row in expired.json()["certificate_rows"]] == ["AIncomplete"]


def test_certificate_type_codes_are_generated_uniquely_per_centre(
    authz_client, session: Session
) -> None:
    centre = _make_centre(session, "PERM")
    user = _make_user(session, "certificate-catalogue")
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    first = authz_client.post(
        "/api/v1/certificate-types",
        json={"centre_id": centre.id, "name": "First Aid"},
    )
    assert first.status_code == 201, first.text
    second = authz_client.post(
        "/api/v1/certificate-types",
        json={"centre_id": centre.id, "name": "First-Aid"},
    )
    assert second.status_code == 201, second.text
    assert first.json()["code"] == "FIRST_AID"
    assert second.json()["code"] == "FIRST_AID_2"


def test_compliance_export_has_provenance_and_neutralises_formula_values(
    authz_client, session: Session
) -> None:
    centre = _make_centre(session, "EXP")
    user = _make_user(session, "compliance-export")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    _make_sevadar(session, centre.id, "=Formula")

    response = authz_client.get(
        f"{API}/export",
        params={"centre_id": centre.id, "as_of": "2026-01-15", "limit": 1},
    )
    assert response.status_code == 200, response.text
    assert response.headers["X-Checksum-SHA256"] == hashlib.sha256(response.content).hexdigest()
    scope = json.loads(response.headers["X-Filter-Scope"])
    assert scope["as_of"] == "2026-01-15"
    assert scope["centres"] == [centre.name]
    assert "'=Formula" in response.content.decode("utf-8")


def test_compliance_export_uses_public_labels(authz_client, session: Session) -> None:
    centre = _make_centre(session, "PUBLIC")
    centre.name = "Melbourne Regional Centre"
    user = _make_user(session, "compliance-public-export")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    _make_sevadar(session, centre.id, "Exported")
    certificate_type = CertificateType(
        centre_id=centre.id,
        name="Working With Children Check",
        code="WWCC",
    )
    session.add(certificate_type)
    session.commit()

    response = authz_client.get(
        f"{API}/export",
        params={
            "centre_id": centre.id,
            "certificate_type_id": certificate_type.id,
        },
    )

    assert response.status_code == 200, response.text
    assert_no_uuid_in_download(response)
    rows = list(csv.reader(io.StringIO(response.text)))
    assert rows[0][1:4] == ["Sevadar", "Sangat", "Centre"]
    assert_plain_words(rows, classification=None, heading_first_cell="Section")
    assert "summary_key" not in response.text
    assert ["Summary item", "Value"] in rows
    assert "Melbourne Regional Centre" in response.text
    assert "Working With Children Check" in response.text
    assert centre.id not in response.text
    assert certificate_type.id not in response.text
    scope = json.loads(response.headers["X-Filter-Scope"])
    assert scope["centres"] == ["Melbourne Regional Centre"]
    assert scope["selected_centre"] == "Melbourne Regional Centre"
    assert scope["certificate_type"] == "Working With Children Check"
    assert not any(key.endswith("_id") for key in scope)


def test_compliance_report_shows_new_card_id(authz_client, session: Session) -> None:
    centre = _make_centre(session, "CMP5")
    user = _make_user(session, "compliance-card-id")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    _make_sevadar(session, centre.id, "Newcomer", card_id="3000425")

    body = authz_client.get(API, params={"centre_id": centre.id}).json()
    assert body["induction_rows"][0]["card_id"] == "3000425"
    assert "simsv1_card_id" not in body["induction_rows"][0]

    export = authz_client.get(f"{API}/export", params={"centre_id": centre.id})
    assert "Card ID" in export.text
    assert "3000425" in export.text
