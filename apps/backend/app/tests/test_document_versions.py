"""Document slot versions, codes and checklist (Plan 09b Package 1)."""

from __future__ import annotations

from datetime import date, timedelta
from io import BytesIO

import pytest
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar, SevadarStatus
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


def _make_user(session: Session, username: str = "doc-admin") -> User:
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


def test_document_type_codes_are_generated_uniquely_per_centre(
    authz_client, session: Session
) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    r1 = authz_client.post(
        f"{API}/sevadar-document-types",
        json={"centre_id": centre.id, "name": "Police Check"},
    )
    assert r1.status_code == 201, r1.text
    assert r1.json()["code"] == "POLICE_CHECK"

    r2 = authz_client.post(
        f"{API}/sevadar-document-types",
        json={"centre_id": centre.id, "name": "Police-Check"},
    )
    assert r2.status_code == 201, r2.text
    assert r2.json()["code"] == "POLICE_CHECK_2"


def test_upload_replaces_active_slot_when_not_allows_multiple(
    authz_client, session: Session
) -> None:
    centre = _make_centre(session)
    user = _make_user(session, "doc-replace")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sd = _make_sevadar(session, centre.id, "Asha")

    created = authz_client.post(
        f"{API}/sevadar-document-types",
        json={
            "centre_id": centre.id,
            "name": "Induction Form",
            "is_required": True,
            "allows_multiple": False,
        },
    )
    assert created.status_code == 201, created.text
    type_id = created.json()["id"]
    pdf = _minimal_pdf()

    first = authz_client.post(
        f"{API}/sevadars/{sd.id}/documents",
        data={"document_type_id": type_id},
        files={"file": ("a.pdf", BytesIO(pdf), "application/pdf")},
    )
    assert first.status_code == 201, first.text
    first_id = first.json()["id"]

    second = authz_client.post(
        f"{API}/sevadars/{sd.id}/documents",
        data={"document_type_id": type_id},
        files={"file": ("b.pdf", BytesIO(pdf), "application/pdf")},
    )
    assert second.status_code == 201, second.text
    assert second.json()["id"] != first_id

    listed = authz_client.get(f"{API}/sevadars/{sd.id}/documents")
    assert listed.status_code == 200
    active = listed.json()
    assert len(active) == 1
    assert active[0]["id"] == second.json()["id"]
    assert active[0]["original_filename"] == "b.pdf"


def test_document_checklist_missing_present_expired_waived(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session, "doc-check")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sd = _make_sevadar(session, centre.id, "Bala")

    required = authz_client.post(
        f"{API}/sevadar-document-types",
        json={
            "centre_id": centre.id,
            "name": "Police Check",
            "is_required": True,
            "requires_expiry": True,
        },
    )
    assert required.status_code == 201, required.text
    type_id = required.json()["id"]

    checklist = authz_client.get(f"{API}/sevadars/{sd.id}/document-checklist")
    assert checklist.status_code == 200, checklist.text
    rows = checklist.json()
    assert len(rows) == 1
    assert rows[0]["status"] == "missing"
    assert rows[0]["document_type_name"] == "Police Check"
    assert "document_type_code" not in rows[0]
    pdf = _minimal_pdf()
    past = (date.today() - timedelta(days=3)).isoformat()
    uploaded = authz_client.post(
        f"{API}/sevadars/{sd.id}/documents",
        data={"document_type_id": type_id, "expiry_date": past},
        files={"file": ("old.pdf", BytesIO(pdf), "application/pdf")},
    )
    assert uploaded.status_code == 201, uploaded.text

    checklist = authz_client.get(f"{API}/sevadars/{sd.id}/document-checklist")
    assert checklist.json()[0]["status"] == "expired"

    waived = authz_client.post(
        f"{API}/sevadars/{sd.id}/documents/waive",
        json={"document_type_id": type_id, "waiver_note": "Centre director approval"},
    )
    assert waived.status_code == 201, waived.text

    checklist = authz_client.get(f"{API}/sevadars/{sd.id}/document-checklist")
    assert checklist.json()[0]["status"] == "waived"
