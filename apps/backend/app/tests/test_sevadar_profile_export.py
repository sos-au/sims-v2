"""Spec 10 RPT-07 — Sevadar profile PDF export."""

from __future__ import annotations

import hashlib

import pytest
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar, SevdarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole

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
        email=email,
        gender=GenderEnum.F,
        birth_year=1990,
    )
    session.add(sangat)
    session.flush()
    sd = Sevadar(sangat_id=sangat.id, status=SevdarStatus.ACTIVE, birth_year=1990)
    session.add(sd)
    session.commit()
    session.refresh(sd)
    return sd


def test_profile_pdf_export_checksum_and_content(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session, "rpt07-admin")
    _assign(session, user, centre.id)
    sevadar = _make_sevadar(session, centre.id)

    authz_client.set_user(user)
    api = f"/api/v1/sevadars/{sevadar.id}/profile/export"
    resp = authz_client.get(api)
    assert resp.status_code == 200, resp.text
    body = resp.content
    assert body.startswith(b"%PDF")
    assert resp.headers["X-Checksum-SHA256"] == hashlib.sha256(body).hexdigest()
    assert resp.headers["X-Classification"] == "TRANSIENT"
    assert ".pdf" in resp.headers.get("Content-Disposition", "")

    audits = session.exec(select(AuditLog).where(AuditLog.action == "sevadar.profile.export")).all()
    assert len(audits) == 1
    assert audits[0].new_value is not None
    assert "checksum_sha256" in audits[0].new_value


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
