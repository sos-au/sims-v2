"""Certificate Compliance Report (Spec 10) — split from the combined compliance report."""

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

API = "/api/v1/reports/certificates"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _make_centre(session: Session, code: str = "CER") -> Centre:
    centre = Centre(name=f"Centre {code}", code=code, state="VIC")
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _make_user(session: Session, username: str = "certificate-admin") -> User:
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
    mobile: str | None = None,
    card_id: str | None = None,
) -> Sevadar:
    sangat = Sangat(
        centre_id=centre_id,
        first_name=first_name,
        last_name="Test",
        gender=GenderEnum.FEMALE,
        mobile=mobile,
    )
    session.add(sangat)
    session.flush()
    sd = Sevadar(sangat_id=sangat.id, status=SevadarStatus.ACTIVE, card_id=card_id)
    session.add(sd)
    session.commit()
    session.refresh(sd)
    return sd


def test_certificate_report_rows_and_summary(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    today = date.today()
    expired_sd = _make_sevadar(session, centre.id, "Expired", mobile="0400111222")
    expiring_sd = _make_sevadar(session, centre.id, "Expiring")
    valid_sd = _make_sevadar(session, centre.id, "Valid")
    _make_sevadar(session, centre.id, "Missing")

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
            sevadar_id=valid_sd.id,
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
    assert summary["expired"] == 1
    assert summary["expiring"] == 1
    assert summary["valid"] == 1
    assert summary["missing"] >= 1

    by_name = {r["first_name"]: r["status"] for r in body["rows"]}
    assert by_name["Expired"] == "EXPIRED"
    assert by_name["Expiring"] == "EXPIRING"
    assert by_name["Valid"] == "VALID"
    assert (
        next(row for row in body["rows"] if row["first_name"] == "Valid")["certificate_type_id"]
        == wwcc.id
    )
    assert by_name["Missing"] == "MISSING"
    assert (
        next(row for row in body["rows"] if row["first_name"] == "Expired")["phone"] == "0400111222"
    )
    assert {row["centre_id"] for row in body["rows"]} == {centre.id}


def test_certificate_report_filters_by_certificate_type_id(authz_client, session: Session) -> None:
    centre = _make_centre(session, "CER2")
    user = _make_user(session, "certificate-multi")
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    today = date.today()
    sevadar = _make_sevadar(session, centre.id, "Driver")

    wwcc = CertificateType(centre_id=centre.id, name="Working With Children", code="WWCC")
    driver = CertificateType(centre_id=centre.id, name="Drivers Licence", code="DRIVER")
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
    assert driver_body["summary"]["expired"] == 1
    assert len(driver_body["rows"]) == 1
    assert driver_body["rows"][0]["status"] == "EXPIRED"


def test_certificate_report_requires_permission(authz_client, session: Session) -> None:
    centre = _make_centre(session, "CER3")
    user = _make_user(session, "certificate-viewer-only")
    _assign(session, user, centre.id, Role.VIEWER)
    certificate_type = CertificateType(
        centre_id=centre.id, name="Working With Children Certificate", code="WWCC"
    )
    session.add(certificate_type)
    session.commit()
    authz_client.set_user(user)

    # VIEWER has reports.certificate.read via READ_PERMISSIONS
    ok = authz_client.get(
        API,
        params={"centre_id": centre.id, "certificate_type_id": certificate_type.id},
    )
    assert ok.status_code == 200, ok.text

    denied = authz_client.get(
        f"{API}/export",
        params={"centre_id": centre.id, "certificate_type_id": certificate_type.id},
    )
    assert denied.status_code in {401, 403}

    missing_type = authz_client.get(API, params={"centre_id": centre.id})
    assert missing_type.status_code == 422


def test_certificate_export_has_provenance(authz_client, session: Session) -> None:
    centre = _make_centre(session, "CER4")
    user = _make_user(session, "certificate-export")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    _make_sevadar(session, centre.id, "=Formula")
    certificate_type = CertificateType(
        centre_id=centre.id, name="Working With Children Certificate", code="WWCC"
    )
    session.add(certificate_type)
    session.commit()

    response = authz_client.get(
        f"{API}/export",
        params={
            "centre_id": centre.id,
            "certificate_type_id": certificate_type.id,
            "as_of": "2026-01-15",
            "limit": 1,
        },
    )
    assert response.status_code == 200, response.text
    assert response.headers["X-Checksum-SHA256"] == hashlib.sha256(response.content).hexdigest()
    scope = json.loads(response.headers["X-Filter-Scope"])
    assert scope["as_of"] == "2026-01-15"
    assert scope["centres"] == [centre.name]
    assert "'=Formula" in response.content.decode("utf-8")


def test_certificate_export_uses_public_labels(authz_client, session: Session) -> None:
    centre = _make_centre(session, "PUBLIC")
    centre.name = "Melbourne Regional Centre"
    user = _make_user(session, "certificate-public-export")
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
        params={"centre_id": centre.id, "certificate_type_id": certificate_type.id},
    )

    assert response.status_code == 200, response.text
    assert_no_uuid_in_download(response)
    rows = list(csv.reader(io.StringIO(response.text)))
    assert rows[0][3] == "Centre"
    assert_plain_words(rows, classification=None, heading_first_cell="Sevadar")
    assert "Melbourne Regional Centre" in response.text
    assert "Working With Children Check" in response.text
    assert centre.id not in response.text
    assert certificate_type.id not in response.text
    scope = json.loads(response.headers["X-Filter-Scope"])
    assert scope["centres"] == ["Melbourne Regional Centre"]
    assert scope["selected_centre"] == "Melbourne Regional Centre"
    assert scope["certificate_type"] == "Working With Children Check"
    assert not any(key.endswith("_id") for key in scope)


def test_certificate_report_shows_new_card_id(authz_client, session: Session) -> None:
    centre = _make_centre(session, "CER5")
    user = _make_user(session, "certificate-card-id")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    _make_sevadar(session, centre.id, "Newcomer", card_id="3000425")
    certificate_type = CertificateType(
        centre_id=centre.id, name="Working With Children Certificate", code="WWCC"
    )
    session.add(certificate_type)
    session.commit()
    params = {"centre_id": centre.id, "certificate_type_id": certificate_type.id}

    body = authz_client.get(API, params=params).json()
    assert body["rows"][0]["card_id"] == "3000425"
    assert "simsv1_card_id" not in body["rows"][0]

    export = authz_client.get(f"{API}/export", params=params)
    assert "Card ID" in export.text
    assert "3000425" in export.text
