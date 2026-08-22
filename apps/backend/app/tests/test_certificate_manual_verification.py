"""Manual verification toggle on sevadar certificates (Not Verified / Verified)."""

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

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]

API = "/api/v1"


def _make_centre(session: Session, code: str = "MEL") -> Centre:
    centre = Centre(name=f"Centre {code}", code=code, state="VIC")
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _make_user(session: Session, username: str = "cert-verify-admin") -> User:
    user = User(username=username, email=f"{username}@sims.org.au")
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _assign(session: Session, user: User, centre_id: str, role: Role = Role.CENTRE_ADMIN) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def _make_sevadar(session: Session, centre_id: str, first_name: str) -> Sevadar:
    sangat = Sangat(centre_id=centre_id, first_name=first_name, last_name="Test")
    session.add(sangat)
    session.flush()
    sd = Sevadar(sangat_id=sangat.id, status=SevdarStatus.ACTIVE)
    session.add(sd)
    session.commit()
    session.refresh(sd)
    return sd


def _make_certificate(session: Session, centre_id: str, sevadar_id: str) -> SevadarCertificate:
    ct = CertificateType(
        centre_id=centre_id,
        name="Working With Children Certificate",
        code="WWCC",
        requires_expiry=True,
    )
    session.add(ct)
    session.flush()
    cert = SevadarCertificate(
        sevadar_id=sevadar_id,
        certificate_type_id=ct.id,
        id_number="ABC-1",
        expiry_date=date.today() + timedelta(days=90),
    )
    session.add(cert)
    session.commit()
    session.refresh(cert)
    return cert


def test_certificate_starts_not_verified(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sd = _make_sevadar(session, centre.id, "Asha")
    _make_certificate(session, centre.id, sd.id)

    detail = authz_client.get(f"{API}/sevadars/{sd.id}")
    assert detail.status_code == 200
    cert = detail.json()["certificates"][0]
    assert cert["manually_verified"] is False
    assert cert["manually_verified_at"] is None


def test_verify_and_unverify_certificate(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sd = _make_sevadar(session, centre.id, "Bala")
    cert = _make_certificate(session, centre.id, sd.id)

    verified = authz_client.post(f"{API}/sevadars/{sd.id}/certificates/{cert.id}/verify")
    assert verified.status_code == 200, verified.text
    body = verified.json()
    assert body["certificate_id"] == cert.id
    assert body["manually_verified"] is True
    assert body["manually_verified_at"]

    detail = authz_client.get(f"{API}/sevadars/{sd.id}")
    cert_row = detail.json()["certificates"][0]
    assert cert_row["manually_verified"] is True
    assert cert_row["manually_verified_at"]

    unverified = authz_client.delete(f"{API}/sevadars/{sd.id}/certificates/{cert.id}/verify")
    assert unverified.status_code == 200, unverified.text
    body = unverified.json()
    assert body["manually_verified"] is False
    assert body["manually_verified_at"] is None

    detail = authz_client.get(f"{API}/sevadars/{sd.id}")
    cert_row = detail.json()["certificates"][0]
    assert cert_row["manually_verified"] is False
    assert cert_row["manually_verified_at"] is None


def test_verify_certificate_not_found(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sd = _make_sevadar(session, centre.id, "Chandra")

    resp = authz_client.post(f"{API}/sevadars/{sd.id}/certificates/missing-id/verify")
    assert resp.status_code == 404


def test_verify_certificate_cross_centre_denied(authz_client, session: Session) -> None:
    centre_a = _make_centre(session, "AAA")
    centre_b = _make_centre(session, "BBB")
    admin_a = _make_user(session, "cert-verify-a")
    admin_b = _make_user(session, "cert-verify-b")
    _assign(session, admin_a, centre_a.id)
    _assign(session, admin_b, centre_b.id)

    sd = _make_sevadar(session, centre_a.id, "Cross")
    cert = _make_certificate(session, centre_a.id, sd.id)

    authz_client.set_user(admin_b)
    denied = authz_client.post(f"{API}/sevadars/{sd.id}/certificates/{cert.id}/verify")
    assert denied.status_code in {403, 404}


def test_replace_certificates_preserves_manual_verification(
    authz_client, session: Session
) -> None:
    """Editing a sevadar's certificate list (full replace) must not silently
    clear a manual verification already recorded for that certificate type."""
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sd = _make_sevadar(session, centre.id, "Deepa")
    cert = _make_certificate(session, centre.id, sd.id)
    type_id = cert.certificate_type_id

    verified = authz_client.post(f"{API}/sevadars/{sd.id}/certificates/{cert.id}/verify")
    assert verified.status_code == 200, verified.text

    updated = authz_client.patch(
        f"{API}/sevadars/{sd.id}",
        json={
            "certificates": [
                {
                    "certificate_type_id": type_id,
                    "id_number": "ABC-2",
                    "expiry_date": (date.today() + timedelta(days=120)).isoformat(),
                }
            ]
        },
    )
    assert updated.status_code == 200, updated.text

    detail = authz_client.get(f"{API}/sevadars/{sd.id}")
    cert_row = detail.json()["certificates"][0]
    assert cert_row["id_number"] == "ABC-2"
    assert cert_row["manually_verified"] is True
    assert cert_row["manually_verified_at"]
