"""Plan 09b Package 3 — presentation filenames on evidence download."""

from __future__ import annotations

from io import BytesIO

import pytest
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import CertificateType, Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.presentation_filenames import (
    build_presentation_filename,
    format_sevadar_number,
    slug_type_code,
)

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]

API = "/api/v1"


def _make_centre(session: Session, code: str = "MEL") -> Centre:
    centre = Centre(name=f"Centre {code}", code=code, state="VIC")
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _make_user(session: Session, username: str = "p3-admin") -> User:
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
    session: Session, centre_id: str, first_name: str, *, simsv1_sevadar_id: int | None = 123
) -> Sevadar:
    sangat = Sangat(
        centre_id=centre_id, first_name=first_name, last_name="Test", gender=GenderEnum.FEMALE
    )
    session.add(sangat)
    session.flush()
    sd = Sevadar(
        sangat_id=sangat.id,
        status=SevadarStatus.ACTIVE,
        simsv1_sevadar_id=simsv1_sevadar_id,
    )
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


def test_presentation_filename_helpers() -> None:
    assert slug_type_code("WWCC") == "wwcc"
    assert slug_type_code(None, "Police Check") == "police-check"
    assert format_sevadar_number(123) == "0123"
    assert (
        build_presentation_filename(
            sevadar_number="0123",
            type_code="wwcc",
            version=2,
            extension="pdf",
        )
        == "SVD-0123-wwcc-v02.pdf"
    )
    from app.services.presentation_filenames import build_guest_handoff_filename

    assert (
        build_guest_handoff_filename(sevadar_number="0123", ops_centre_code="MEL")
        == "SVD-0123-guest-handoff-mel-v01.json"
    )


def test_document_download_uses_presentation_filename(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sd = _make_sevadar(session, centre.id, "Asha", simsv1_sevadar_id=123)

    dtype = authz_client.post(
        f"{API}/sevadar-document-types",
        json={
            "centre_id": centre.id,
            "name": "Police Check",
            "is_required": True,
        },
    )
    assert dtype.status_code == 201, dtype.text
    type_id = dtype.json()["id"]

    up = authz_client.post(
        f"{API}/sevadars/{sd.id}/documents",
        data={"document_type_id": type_id},
        files={"file": ("scan.pdf", BytesIO(_minimal_pdf()), "application/pdf")},
    )
    assert up.status_code == 201, up.text
    file_id = up.json()["file_id"]

    served = authz_client.get(f"{API}/files/{file_id}")
    assert served.status_code == 200, served.text
    disposition = served.headers.get("Content-Disposition", "")
    assert 'filename="SVD-0123-police-check-v01.pdf"' in disposition
    assert "attachment" in disposition


def test_document_replace_bumps_presentation_version(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session, "p3-replace")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sd = _make_sevadar(session, centre.id, "Bala", simsv1_sevadar_id=45)

    dtype = authz_client.post(
        f"{API}/sevadar-document-types",
        json={"centre_id": centre.id, "name": "Seva App"},
    )
    assert dtype.status_code == 201, dtype.text
    type_id = dtype.json()["id"]

    first = authz_client.post(
        f"{API}/sevadars/{sd.id}/documents",
        data={"document_type_id": type_id},
        files={"file": ("a.pdf", BytesIO(_minimal_pdf()), "application/pdf")},
    )
    assert first.status_code == 201, first.text

    second = authz_client.post(
        f"{API}/sevadars/{sd.id}/documents",
        data={"document_type_id": type_id},
        files={"file": ("b.pdf", BytesIO(_minimal_pdf()), "application/pdf")},
    )
    assert second.status_code == 201, second.text
    file_id = second.json()["file_id"]

    served = authz_client.get(f"{API}/files/{file_id}")
    assert served.status_code == 200, served.text
    assert 'filename="SVD-0045-seva-app-v02.pdf"' in served.headers.get("Content-Disposition", "")


def test_certificate_evidence_download_uses_presentation_filename(
    authz_client, session: Session
) -> None:
    centre = _make_centre(session)
    user = _make_user(session, "p3-cert")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sd = _make_sevadar(session, centre.id, "Chet", simsv1_sevadar_id=123)

    ct = CertificateType(
        centre_id=centre.id,
        name="Working With Children Certificate",
        code="WWCC",
        requires_expiry=True,
    )
    session.add(ct)
    session.commit()
    session.refresh(ct)

    created = authz_client.patch(
        f"{API}/sevadars/{sd.id}",
        json={"certificates": [{"certificate_type_id": ct.id, "id_number": "W-1"}]},
    )
    assert created.status_code == 200, created.text
    cert_id = created.json()["certificates"][0]["id"]

    up = authz_client.post(
        f"{API}/sevadars/{sd.id}/certificates/{cert_id}/evidence",
        files={"file": ("wwcc.pdf", BytesIO(_minimal_pdf()), "application/pdf")},
    )
    assert up.status_code == 200, up.text
    file_id = up.json()["file_id"]

    served = authz_client.get(f"{API}/files/{file_id}")
    assert served.status_code == 200, served.text
    assert 'filename="SVD-0123-wwcc-v01.pdf"' in served.headers.get("Content-Disposition", "")


def test_document_download_uses_human_ref_when_legacy_id_missing(
    authz_client, session: Session
) -> None:
    from sqlalchemy import text

    from app.core.time import utc_now
    from app.models.identifier_alias import ExternalIdentifierAlias, IdentifierType

    centre = _make_centre(session, "HBA")
    user = _make_user(session, "p3-href")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sd = _make_sevadar(session, centre.id, "Dev", simsv1_sevadar_id=None)

    session.add(
        ExternalIdentifierAlias(
            source_system="sims",
            namespace="SVD-HBA",
            identifier_type=IdentifierType.HUMAN_REF,
            entity_type="sevadar",
            external_id="SVD-HBA-000008",
            site_scope=centre.id,
            entity_uuid=sd.id,
            valid_from=utc_now(),
            active_key=f"sims:SVD-HBA:sevadar:SVD-HBA-000008:{centre.id}",
        )
    )
    session.commit()
    # Demo/migrated rows store enum *names* (HUMAN_REF), not values (human_ref).
    session.execute(
        text(
            "UPDATE external_identifier_alias SET identifier_type = 'HUMAN_REF' "
            "WHERE entity_uuid = :id"
        ),
        {"id": sd.id},
    )
    session.commit()

    dtype = authz_client.post(
        f"{API}/sevadar-document-types",
        json={"centre_id": centre.id, "name": "Seva Application"},
    )
    assert dtype.status_code == 201, dtype.text
    type_id = dtype.json()["id"]

    up = authz_client.post(
        f"{API}/sevadars/{sd.id}/documents",
        data={"document_type_id": type_id},
        files={"file": ("app.pdf", BytesIO(_minimal_pdf()), "application/pdf")},
    )
    assert up.status_code == 201, up.text
    file_id = up.json()["file_id"]

    served = authz_client.get(f"{API}/files/{file_id}")
    assert served.status_code == 200, served.text
    assert 'filename="SVD-000008-seva-application-v01.pdf"' in served.headers.get(
        "Content-Disposition", ""
    )
