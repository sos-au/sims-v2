"""Certificate scan evidence as protected File uploads (Plan 09b Package 2)."""

from __future__ import annotations

from datetime import date, timedelta
from io import BytesIO

import pytest
from sqlmodel import Session, select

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


def _make_user(session: Session, username: str = "cert-admin") -> User:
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


def _minimal_pdf() -> bytes:
    return (
        b"%PDF-1.4\n"
        b"1 0 obj<< /Type /Catalog /Pages 2 0 R >>endobj\n"
        b"2 0 obj<< /Type /Pages /Kids [3 0 R] /Count 1 >>endobj\n"
        b"3 0 obj<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>endobj\n"
        b"trailer<< /Root 1 0 R >>\n%%EOF\n"
    )


def test_certificate_evidence_upload_serve_replace_and_delete(
    authz_client, session: Session
) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sd = _make_sevadar(session, centre.id, "Asha")

    ct = CertificateType(
        centre_id=centre.id,
        name="Working With Children Certificate",
        code="WWCC",
        requires_expiry=True,
    )
    session.add(ct)
    session.flush()
    cert = SevadarCertificate(
        sevadar_id=sd.id,
        certificate_type_id=ct.id,
        id_number="ABC-1",
        expiry_date=date.today() + timedelta(days=90),
    )
    session.add(cert)
    session.commit()
    session.refresh(cert)

    pdf = _minimal_pdf()
    uploaded = authz_client.post(
        f"{API}/sevadars/{sd.id}/certificates/{cert.id}/evidence",
        files={"file": ("wwcc.pdf", BytesIO(pdf), "application/pdf")},
    )
    assert uploaded.status_code == 200, uploaded.text
    body = uploaded.json()
    assert body["file_id"]
    file_id = body["file_id"]

    detail = authz_client.get(f"{API}/sevadars/{sd.id}")
    assert detail.status_code == 200
    certs = detail.json()["certificates"]
    assert len(certs) == 1
    assert certs[0]["id"] == cert.id
    assert certs[0]["file_id"] == file_id
    assert certs[0]["has_evidence"] is True

    served = authz_client.get(f"{API}/files/{file_id}")
    assert served.status_code == 200
    assert served.content.startswith(b"%PDF")
    served.close()

    replaced = authz_client.post(
        f"{API}/sevadars/{sd.id}/certificates/{cert.id}/evidence",
        files={"file": ("wwcc2.pdf", BytesIO(pdf), "application/pdf")},
    )
    assert replaced.status_code == 200, replaced.text
    new_file_id = replaced.json()["file_id"]
    assert new_file_id != file_id
    old_resp = authz_client.get(f"{API}/files/{file_id}")
    assert old_resp.status_code == 404
    old_resp.close()
    new_resp = authz_client.get(f"{API}/files/{new_file_id}")
    assert new_resp.status_code == 200
    new_resp.close()

    deleted = authz_client.delete(f"{API}/sevadars/{sd.id}/certificates/{cert.id}/evidence")
    assert deleted.status_code == 200
    gone = authz_client.get(f"{API}/files/{new_file_id}")
    assert gone.status_code == 404
    gone.close()
    detail = authz_client.get(f"{API}/sevadars/{sd.id}")
    assert detail.json()["certificates"][0]["has_evidence"] is False
    assert detail.json()["certificates"][0]["file_id"] is None


def test_certificate_evidence_cross_centre_denied(authz_client, session: Session) -> None:
    centre_a = _make_centre(session, "AAA")
    centre_b = _make_centre(session, "BBB")
    admin_a = _make_user(session, "cert-a")
    admin_b = _make_user(session, "cert-b")
    _assign(session, admin_a, centre_a.id)
    _assign(session, admin_b, centre_b.id)

    sd = _make_sevadar(session, centre_a.id, "Cross")
    ct = CertificateType(centre_id=centre_a.id, name="First Aid", code="FA")
    session.add(ct)
    session.flush()
    cert = SevadarCertificate(sevadar_id=sd.id, certificate_type_id=ct.id)
    session.add(cert)
    session.commit()
    session.refresh(cert)

    authz_client.set_user(admin_a)
    uploaded = authz_client.post(
        f"{API}/sevadars/{sd.id}/certificates/{cert.id}/evidence",
        files={"file": ("a.pdf", BytesIO(_minimal_pdf()), "application/pdf")},
    )
    assert uploaded.status_code == 200, uploaded.text
    file_id = uploaded.json()["file_id"]

    authz_client.set_user(admin_b)
    assert authz_client.get(f"{API}/files/{file_id}").status_code == 403
    denied = authz_client.post(
        f"{API}/sevadars/{sd.id}/certificates/{cert.id}/evidence",
        files={"file": ("b.pdf", BytesIO(_minimal_pdf()), "application/pdf")},
    )
    assert denied.status_code in {403, 404}
