"""Spec 10 RPT-07 — Sevadar profile PDF export."""

from __future__ import annotations

import hashlib
import re
import zlib
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest
from sqlmodel import Session, select

from app.api.routes.sevadars import SevadarUpdate
from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.seva import Seva, SevaStatus
from app.models.seva_area import Event, EventType, SevaArea
from app.models.sevadar import (
    CertificateReviewStatus,
    CertificateType,
    Sevadar,
    SevadarCertificate,
    SevadarStatus,
)
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.sevadar_profile_pdf import (
    ProfileCertItem,
    ProfileEmergencyContact,
    ProfileSevaHistoryItem,
    SevadarProfilePdfInput,
    render_sevadar_profile_pdf,
)
from app.tests.export_assertions import assert_no_uuid_in_download

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _make_centre(session: Session, code: str = "PRF") -> Centre:
    centre = Centre(name=f"Centre {code}", code=code, state="NSW")
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _make_user(session: Session, username: str) -> User:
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
    first_name: str = "Asha",
    *,
    last_name: str = "Profile",
    mobile: str = "0400123456",
    email: str = "asha@example.com",
) -> Sevadar:
    sangat = Sangat(
        centre_id=centre_id,
        first_name=first_name,
        last_name=last_name,
        mobile=mobile,
        gender=GenderEnum.FEMALE,
    )
    session.add(sangat)
    session.flush()
    sd = Sevadar(
        sangat_id=sangat.id,
        status=SevadarStatus.ACTIVE,
        email=email,
        birth_year=1990,
    )
    session.add(sd)
    session.commit()
    session.refresh(sd)
    return sd


def _pdf_content_bytes(pdf_bytes: bytes) -> bytes:
    """Concatenate zlib-decompressed page content streams for assertions."""
    chunks: list[bytes] = []
    for part in re.findall(rb"stream\r?\n(.*?)\r?\nendstream", pdf_bytes, re.S):
        try:
            chunks.append(zlib.decompress(part))
        except zlib.error:
            continue
    return b"\n".join(chunks)


def test_profile_pdf_export_checksum_and_content(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session, "rpt07-admin")
    _assign(session, user, centre.id)
    sevadar = _make_sevadar(session, centre.id)

    authz_client.set_user(user)
    api = f"/api/v1/sevadars/{sevadar.id}/profile/export"
    resp = authz_client.get(api)
    assert resp.status_code == 200, resp.text
    assert_no_uuid_in_download(resp)
    body = resp.content
    assert body.startswith(b"%PDF")
    assert resp.headers["X-Checksum-SHA256"] == hashlib.sha256(body).hexdigest()
    assert resp.headers["X-Classification"] == "TRANSIENT"
    assert ".pdf" in resp.headers.get("Content-Disposition", "")
    assert "X-Generation-Id" not in resp.headers

    audits = session.exec(select(AuditLog).where(AuditLog.action == "sevadar.profile.export")).all()
    assert len(audits) == 1
    assert audits[0].new_value is not None
    assert "checksum_sha256" in audits[0].new_value


def test_profile_pdf_export_maps_expired_certificate_and_expiry(
    authz_client, session: Session
) -> None:
    centre = _make_centre(session, "EXP")
    user = _make_user(session, "rpt07-expired")
    _assign(session, user, centre.id)
    sevadar = _make_sevadar(session, centre.id)
    certificate_type = CertificateType(
        centre_id=centre.id,
        name="Working With Children Check",
        code="WWCC",
        requires_expiry=True,
        show_on_report=True,
    )
    session.add(certificate_type)
    session.flush()
    session.add(
        SevadarCertificate(
            sevadar_id=sevadar.id,
            certificate_type_id=certificate_type.id,
            expiry_date=date(2020, 1, 1),
            review_status=CertificateReviewStatus.SIGHTED,
        )
    )
    session.commit()

    authz_client.set_user(user)
    resp = authz_client.get(f"/api/v1/sevadars/{sevadar.id}/profile/export")

    assert resp.status_code == 200, resp.text
    assert b"Certificate statuses: Expired" in resp.content
    assert b"Certificate expiry dates: Working With Children Check: 01 Jan 2020" in resp.content


def test_profile_pdf_export_denied_without_permission(authz_client, session: Session) -> None:
    centre = _make_centre(session, "DEN")
    user = _make_user(session, "rpt07-viewer")
    _assign(session, user, centre.id, role=Role.VIEWER)
    sevadar = _make_sevadar(session, centre.id)

    authz_client.set_user(user)
    api = f"/api/v1/sevadars/{sevadar.id}/profile/export"
    resp = authz_client.get(api)
    assert resp.status_code == 403
    denied = session.exec(
        select(AuditLog).where(AuditLog.action == "sevadar.profile.export.denied")
    ).all()
    assert len(denied) >= 1


def test_profile_pdf_rejects_non_latin_text(authz_client, session: Session) -> None:
    centre = _make_centre(session, "LAT")
    user = _make_user(session, "rpt07-latin")
    _assign(session, user, centre.id)
    sevadar = _make_sevadar(session, centre.id, first_name=chr(0x0905))

    authz_client.set_user(user)
    resp = authz_client.get(f"/api/v1/sevadars/{sevadar.id}/profile/export")

    assert resp.status_code == 422
    assert resp.json()["detail"] == "PDF output supports Latin characters only."


def test_profile_pdf_layout_contains_v1_section_markers() -> None:
    data = SevadarProfilePdfInput(
        sevadar_id="SVD-TEST-1",
        first_name="Asha",
        last_name="Profile",
        mobile="0400123456",
        email="asha@example.com",
        suburb="Hobart",
        state="TAS",
        centre_name="Hobart Centre",
        birth_year=1990,
        languages=["English", "Punjabi"],
        certificates=[ProfileCertItem(name="WWCC")],
        emergency_contacts=[
            ProfileEmergencyContact(name="Ravi", phone="0411222333", is_primary=True)
        ],
        current_occupation="Engineer",
        relevant_experience_yrs=5,
        seva_history=[],
        reference_year=2026,
        photo_bytes=None,
    )
    body = render_sevadar_profile_pdf(
        data,
        generated_at=datetime(2026, 8, 10, 12, 0, tzinfo=UTC),
        display_timezone=ZoneInfo("Australia/Hobart"),
    )
    assert body.startswith(b"%PDF")
    content = _pdf_content_bytes(body)
    # Three full-width v1 section bars (Personal / Work / Seva History).
    assert len(re.findall(rb"510\.24 [-\d.]+ re f", content)) == 3
    assert b"0 0.4863 0.6824 rg" in content
    assert b"LiberationSans" in body


def test_profile_pdf_includes_expired_certificate_status() -> None:
    data = SevadarProfilePdfInput(
        sevadar_id="SVD-EXPIRED-1",
        first_name="Asha",
        last_name="Expired",
        mobile=None,
        email=None,
        suburb=None,
        state=None,
        centre_name="Hobart",
        birth_year=None,
        languages=[],
        certificates=[ProfileCertItem(name="WWCC", status="Expired", expiry_date="2026-08-01")],
        emergency_contacts=[],
        current_occupation=None,
        relevant_experience_yrs=None,
        seva_history=[],
        reference_year=2026,
    )
    body = render_sevadar_profile_pdf(
        data,
        generated_at=datetime(2026, 8, 10, 12, 0, tzinfo=UTC),
        display_timezone=ZoneInfo("Australia/Hobart"),
    )
    assert b"Certificate expiry dates: WWCC: 01 Aug 2026" in body
    assert b"Certificate statuses: Expired" in body


def test_profile_pdf_accepts_jpeg_photo() -> None:
    jpeg = (
        b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
        b"\xff\xdb\x00C\x00\x08\x06\x06\x07\x06\x05\x08\x07\x07\x07\t\t"
        b"\x08\n\x0c\x14\r\x0c\x0b\x0b\x0c\x19\x12\x13\x0f\x14\x1d\x1a"
        b"\x1f\x1e\x1d\x1a\x1c\x1c $.' \",#\x1c\x1c(7),01444\x1f'9=82<.342"
        b"\xff\xc0\x00\x0b\x08\x00\x01\x00\x01\x01\x01\x11\x00"
        b"\xff\xc4\x00\x1f\x00\x00\x01\x05\x01\x01\x01\x01\x01\x01\x00\x00\x00"
        b"\x00\x00\x00\x00\x00\x01\x02\x03\x04\x05\x06\x07\x08\t\n\x0b"
        b"\xff\xda\x00\x08\x01\x01\x00\x00?\x00\xaa\xff\xd9"
    )
    data = SevadarProfilePdfInput(
        sevadar_id="SVD-PHOTO-1",
        first_name="Asha",
        last_name="Photo",
        mobile=None,
        email=None,
        suburb=None,
        state=None,
        centre_name="Hobart",
        birth_year=None,
        languages=[],
        certificates=[],
        emergency_contacts=[],
        current_occupation=None,
        relevant_experience_yrs=None,
        seva_history=[
            ProfileSevaHistoryItem(
                category="Satsang",
                area="Langar",
                role="SEVADAR",
                status="ACTIVE",
                start_date="2024-01-15",
                end_date=None,
            )
        ],
        reference_year=2026,
        photo_bytes=jpeg,
        photo_suffix=".jpg",
    )
    body = render_sevadar_profile_pdf(
        data,
        generated_at=datetime(2026, 8, 10, 12, 0, tzinfo=UTC),
        display_timezone=ZoneInfo("Australia/Hobart"),
    )
    assert body.startswith(b"%PDF")
    assert b"/Subtype /Image" in body
    content = _pdf_content_bytes(body)
    assert len(re.findall(rb"510\.24 [-\d.]+ re f", content)) == 3


def test_sevadar_update_accepts_relevant_experience() -> None:
    update = SevadarUpdate(relevant_experience_yrs=4.5)
    assert update.relevant_experience_yrs == 4.5


def test_sangat_detail_does_not_expose_sevadar_owned_fields(authz_client, session: Session) -> None:
    centre = _make_centre(session, "OWN")
    user = _make_user(session, "ownership-check")
    _assign(session, user, centre.id)
    sevadar = _make_sevadar(session, centre.id)

    event_type = EventType(code="OWN-ET", name="Ownership test event")
    category = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event_type.id,
        name="Seva category",
        code="CATEGORY",
        depth=0,
    )
    area = SevaArea(
        parent_centre_id=centre.id,
        parent_id=category.id,
        event_type_id=event_type.id,
        name="Seva area",
        code="AREA",
        depth=1,
    )
    event = Event(
        centre_id=centre.id,
        event_type_id=event_type.id,
        name="Ownership test seva",
    )
    session.add_all([event_type, category, area, event])
    session.add(
        Seva(
            sevadar_id=sevadar.id,
            event_id=event.id,
            seva_area_id=area.id,
            start_date=date(2026, 1, 1),
        )
    )
    session.commit()

    authz_client.set_user(user)
    response = authz_client.get(f"/api/v1/sangat/{sevadar.sangat_id}")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["seva_area"] == "Seva category · Seva area"
    summary = body["sevadar"]
    # Email stays sevadar-profile-only; Pipeline fields are intentionally on the
    # Sangat detail summary so the waitlist form can hydrate them.
    assert "email" not in summary
    assert summary["birth_year"] == 1990
    assert "current_occupation" in summary


def test_sangat_detail_skips_deleted_active_seva_for_area_label(
    authz_client, session: Session
) -> None:
    centre = _make_centre(session, "DEL")
    user = _make_user(session, "deleted-seva")
    _assign(session, user, centre.id)
    sevadar = _make_sevadar(session, centre.id)

    event_type = EventType(code="DEL-ET", name="Deleted Seva test event")
    category = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event_type.id,
        name="Valid category",
        code="VALID-CATEGORY",
        depth=0,
    )
    valid_area = SevaArea(
        parent_centre_id=centre.id,
        parent_id=category.id,
        event_type_id=event_type.id,
        name="Valid area",
        code="VALID-AREA",
        depth=1,
    )
    deleted_category = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event_type.id,
        name="Deleted category",
        code="DELETED-CATEGORY",
        depth=0,
    )
    deleted_area = SevaArea(
        parent_centre_id=centre.id,
        parent_id=deleted_category.id,
        event_type_id=event_type.id,
        name="Deleted area",
        code="DELETED-AREA",
        depth=1,
    )
    event = Event(
        centre_id=centre.id,
        event_type_id=event_type.id,
        name="Deleted Seva test event",
    )
    session.add_all([event_type, category, valid_area, deleted_category, deleted_area, event])
    session.add_all(
        [
            Seva(
                sevadar_id=sevadar.id,
                event_id=event.id,
                seva_area_id=deleted_area.id,
                status=SevaStatus.ACTIVE,
                start_date=date(2026, 2, 1),
                deleted_at=datetime(2026, 2, 2),
            ),
            Seva(
                sevadar_id=sevadar.id,
                event_id=event.id,
                seva_area_id=valid_area.id,
                status=SevaStatus.ACTIVE,
                start_date=date(2026, 1, 1),
            ),
        ]
    )
    session.commit()

    authz_client.set_user(user)
    response = authz_client.get(f"/api/v1/sangat/{sevadar.sangat_id}")

    assert response.status_code == 200, response.text
    assert response.json()["seva_area"] == "Valid category · Valid area"
