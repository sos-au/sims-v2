"""Manual verification toggle on sevadar certificates (Not Verified / Verified)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import CertificateType, Sevadar, SevadarCertificate, SevadarStatus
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
    sangat = Sangat(
        centre_id=centre_id, first_name=first_name, last_name="Test", gender=GenderEnum.FEMALE
    )
    session.add(sangat)
    session.flush()
    sd = Sevadar(sangat_id=sangat.id, status=SevadarStatus.ACTIVE)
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
    verified_at = body["manually_verified_at"]

    repeated_verify = authz_client.post(f"{API}/sevadars/{sd.id}/certificates/{cert.id}/verify")
    assert repeated_verify.status_code == 200, repeated_verify.text
    assert repeated_verify.json()["manually_verified_at"] == verified_at

    verify_rows = session.exec(
        select(AuditLog).where(
            AuditLog.action == "sevadar.certificate_verify",
            AuditLog.entity_id == cert.id,
        )
    ).all()
    assert len(verify_rows) == 1
    verify_row = verify_rows[0]
    assert verify_row.created_by == user.id
    assert verify_row.centre_id == centre.id
    assert verify_row.field == "manually_verified"
    assert verify_row.old_value == "False"
    assert verify_row.new_value == "True"

    detail = authz_client.get(f"{API}/sevadars/{sd.id}")
    cert_row = detail.json()["certificates"][0]
    assert cert_row["manually_verified"] is True
    assert cert_row["manually_verified_at"]
    assert cert_row["manually_verified_at"].endswith("+00:00")

    unverified = authz_client.delete(f"{API}/sevadars/{sd.id}/certificates/{cert.id}/verify")
    assert unverified.status_code == 200, unverified.text
    body = unverified.json()
    assert body["manually_verified"] is False
    assert body["manually_verified_at"] is None

    repeated_unverify = authz_client.delete(f"{API}/sevadars/{sd.id}/certificates/{cert.id}/verify")
    assert repeated_unverify.status_code == 200, repeated_unverify.text
    assert repeated_unverify.json()["manually_verified"] is False

    unverify_rows = session.exec(
        select(AuditLog).where(
            AuditLog.action == "sevadar.certificate_unverify",
            AuditLog.entity_id == cert.id,
        )
    ).all()
    assert len(unverify_rows) == 1
    unverify_row = unverify_rows[0]
    assert unverify_row.created_by == user.id
    assert unverify_row.centre_id == centre.id
    assert unverify_row.field == "manually_verified"
    assert unverify_row.old_value == "True"
    assert unverify_row.new_value == "False"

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


def test_verify_certificate_requires_write_permission(authz_client, session: Session) -> None:
    centre = _make_centre(session, "READ")
    viewer = _make_user(session, "cert-verify-viewer")
    _assign(session, viewer, centre.id, Role.VIEWER)
    sd = _make_sevadar(session, centre.id, "Viewer")
    cert = _make_certificate(session, centre.id, sd.id)

    authz_client.set_user(viewer)
    denied = authz_client.post(f"{API}/sevadars/{sd.id}/certificates/{cert.id}/verify")
    assert denied.status_code == 403


def test_replace_certificates_preserves_manual_verification(authz_client, session: Session) -> None:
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


def test_certificate_comment_round_trips_and_blank_clears(authz_client, session: Session) -> None:
    centre = _make_centre(session, "CMT")
    user = _make_user(session, "cert-comment")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sd = _make_sevadar(session, centre.id, "Comment")
    cert = _make_certificate(session, centre.id, sd.id)
    type_id = cert.certificate_type_id

    def patch(comment):
        resp = authz_client.patch(
            f"{API}/sevadars/{sd.id}",
            json={"certificates": [{"certificate_type_id": type_id, "comment": comment}]},
        )
        assert resp.status_code == 200, resp.text
        return authz_client.get(f"{API}/sevadars/{sd.id}").json()["certificates"][0]["comment"]

    assert patch("  Class HR  ") == "Class HR"
    assert patch("   ") is None


def test_replace_certificates_does_not_copy_verification_between_duplicate_types(
    authz_client, session: Session
) -> None:
    centre = _make_centre(session, "DUP")
    user = _make_user(session, "cert-verify-duplicate")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sd = _make_sevadar(session, centre.id, "Duplicate")
    verified = _make_certificate(session, centre.id, sd.id)
    duplicate = SevadarCertificate(
        sevadar_id=sd.id,
        certificate_type_id=verified.certificate_type_id,
        id_number="ABC-2",
        expiry_date=date.today() + timedelta(days=180),
    )
    session.add(duplicate)
    session.commit()

    response = authz_client.post(f"{API}/sevadars/{sd.id}/certificates/{verified.id}/verify")
    assert response.status_code == 200, response.text

    duplicate_request = authz_client.patch(
        f"{API}/sevadars/{sd.id}",
        json={
            "certificates": [
                {
                    "certificate_type_id": verified.certificate_type_id,
                    "id_number": "ABC-2",
                    "expiry_date": (date.today() + timedelta(days=180)).isoformat(),
                },
                {
                    "certificate_type_id": verified.certificate_type_id,
                    "id_number": "ABC-3",
                    "expiry_date": (date.today() + timedelta(days=240)).isoformat(),
                },
            ]
        },
    )
    assert duplicate_request.status_code == 422

    updated = authz_client.patch(
        f"{API}/sevadars/{sd.id}",
        json={
            "certificates": [
                {
                    "certificate_type_id": verified.certificate_type_id,
                    "id_number": "ABC-2",
                    "expiry_date": (date.today() + timedelta(days=180)).isoformat(),
                }
            ]
        },
    )
    assert updated.status_code == 200, updated.text
    rows = session.exec(
        select(SevadarCertificate).where(SevadarCertificate.sevadar_id == sd.id)
    ).all()
    assert len(rows) == 1
    assert rows[0].id_number == "ABC-2"
    assert rows[0].manually_verified is False


def test_certificate_replace_can_set_manual_verification(authz_client, session: Session) -> None:
    centre = _make_centre(session, "CMV")
    user = _make_user(session, "cert-manual-create")
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    sd = _make_sevadar(session, centre.id, "Create")
    ct = CertificateType(
        centre_id=centre.id,
        name="Police Check",
        code="NPC",
        requires_expiry=False,
    )
    session.add(ct)
    session.commit()
    session.refresh(ct)

    created = authz_client.patch(
        f"{API}/sevadars/{sd.id}",
        json={
            "certificates": [
                {
                    "certificate_type_id": ct.id,
                    "id_number": "PC-9",
                    "expiry_date": None,
                    "manually_verified": True,
                }
            ]
        },
    )
    assert created.status_code == 200, created.text
    cert = next(c for c in created.json()["certificates"] if c["name"] == "Police Check")
    assert cert["manually_verified"] is True
    assert cert["manually_verified_at"]
    # Sighted/Not sighted is no longer a display status.
    assert cert["status"] != "NOT_SIGHTED"
    assert cert["status"] in {"NONE", "VALID", "EXPIRING", "EXPIRED", "PENDING", "WAIVED"}

    cleared = authz_client.patch(
        f"{API}/sevadars/{sd.id}",
        json={
            "certificates": [
                {
                    "certificate_type_id": ct.id,
                    "id_number": "PC-9",
                    "expiry_date": None,
                    "manually_verified": False,
                }
            ]
        },
    )
    assert cleared.status_code == 200, cleared.text
    cert = next(c for c in cleared.json()["certificates"] if c["name"] == "Police Check")
    assert cert["manually_verified"] is False
    assert cert["manually_verified_at"] is None
