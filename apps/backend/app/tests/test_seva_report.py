"""Spec 10 RPT-04 — Seva Report with dynamic certificate columns."""

from __future__ import annotations

import csv
import hashlib
import io
from datetime import date

import pytest
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.family import Family, FamilySangat
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat, SangatAddress, SangatStatus, TitleEnum
from app.models.seva import Seva, SevaRole, SevaStatus
from app.models.seva_area import Event, EventType, SevaArea
from app.models.sevadar import CertificateType, Sevadar, SevadarCertificate, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services import seva_report as seva_report_service
from app.tests.export_assertions import (
    assert_no_iso_stamp_in_header_rows,
    assert_no_uuid_in_download,
    assert_plain_words,
)

API = "/api/v1/reports/seva"
EXPORT = f"{API}/export"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _make_centre(session: Session, code: str = "SVR") -> Centre:
    centre = Centre(name=f"Centre {code}", code=code, state="VIC")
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


def _taxonomy(
    session: Session, parent_centre_id: str, suffix: str = "A"
) -> tuple[EventType, SevaArea, SevaArea, SevaArea]:
    et = EventType(code=f"ET-{suffix}", name=f"Type {suffix}")
    cat = SevaArea(
        parent_centre_id=parent_centre_id,
        event_type_id=et.id,
        name="Property",
        code=f"CAT.{suffix}",
        depth=0,
    )
    area = SevaArea(
        parent_centre_id=parent_centre_id,
        event_type_id=et.id,
        parent_id=cat.id,
        name="Kitchen",
        code=f"AREA.{suffix}",
        depth=1,
    )
    leaf = SevaArea(
        parent_centre_id=parent_centre_id,
        event_type_id=et.id,
        parent_id=area.id,
        name="Dishwash",
        code=f"LEAF.{suffix}",
        depth=2,
    )
    session.add_all([et, cat, area, leaf])
    session.commit()
    for obj in (et, cat, area, leaf):
        session.refresh(obj)
    return et, cat, area, leaf


def _make_sevadar(
    session: Session,
    centre_id: str,
    first_name: str,
    *,
    last_name: str = "Worker",
    title: TitleEnum | None = TitleEnum.MR,
    mobile: str = "0400123456",
    email: str = "worker@example.com",
) -> Sevadar:
    sangat = Sangat(
        centre_id=centre_id,
        first_name=first_name,
        last_name=last_name,
        title=title,
        mobile=mobile,
        gender=GenderEnum.FEMALE,
    )
    session.add(sangat)
    session.flush()
    session.add(
        SangatAddress(
            sangat_id=sangat.id,
            suburb="Footscray",
            postcode="3011",
            state="VIC",
            is_primary=True,
        )
    )
    sd = Sevadar(
        sangat_id=sangat.id,
        status=SevadarStatus.ACTIVE,
        birth_year=1985,
        email=email,
    )
    session.add(sd)
    session.commit()
    session.refresh(sd)
    return sd


def test_seva_report_rows_and_dynamic_cert_columns(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session, "seva-rpt-admin")
    _assign(session, user, centre.id)
    et, cat, area, leaf = _taxonomy(session, centre.id)
    event = Event(centre_id=centre.id, event_type_id=et.id, name="Weekly", is_active=True)
    session.add(event)
    session.flush()

    sd = _make_sevadar(session, centre.id, "Asha")
    sd.seva_continuous_start_date = date(2020, 3, 1)
    family = Family(centre_id=centre.id, suburb="Richmond")
    session.add(family)
    session.flush()
    session.add(FamilySangat(family_id=family.id, sangat_id=sd.sangat_id))
    session.add(
        Seva(
            sevadar_id=sd.id,
            event_id=event.id,
            seva_area_id=leaf.id,
            role=SevaRole.RELIEF_SEVADAR,
            status=SevaStatus.ACTIVE,
            start_date=date(2024, 1, 15),
        )
    )
    inactive = _make_sevadar(session, centre.id, "Inactive")
    session.add(
        Seva(
            sevadar_id=inactive.id,
            event_id=event.id,
            seva_area_id=leaf.id,
            status=SevaStatus.INACTIVE,
            start_date=date(2023, 1, 1),
        )
    )

    wwcc = CertificateType(
        centre_id=centre.id,
        name="Working With Children",
        code="WWCC",
        show_on_report=True,
        requires_expiry=True,
    )
    hidden = CertificateType(
        centre_id=centre.id,
        name="Internal Only",
        code="INT",
        show_on_report=False,
    )
    empty = CertificateType(
        centre_id=centre.id,
        name="First Aid",
        code="FA",
        show_on_report=True,
    )
    session.add_all([wwcc, hidden, empty])
    session.flush()
    session.add(
        SevadarCertificate(
            sevadar_id=sd.id,
            certificate_type_id=wwcc.id,
            id_number="WWCC-99",
            expiry_date=date(2027, 6, 1),
        )
    )
    session.add(
        SevadarCertificate(
            sevadar_id=sd.id,
            certificate_type_id=hidden.id,
            id_number="HIDE-1",
            expiry_date=date(2026, 1, 1),
        )
    )
    session.commit()

    authz_client.set_user(user)
    resp = authz_client.get(API, params={"centre_id": centre.id})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["summary"]["row_count"] == 1
    assert body["certificate_columns"] == ["First Aid", "Working With Children"]
    row = body["rows"][0]
    assert row["serial_no"] == 1
    assert row["title"] == "MR"
    assert row["first_name"] == "Asha"
    assert row["last_name"] == "Worker"
    assert row["suburb"] == "Richmond"
    assert row["category_name"] == "Property"
    assert row["area_name"] == "Kitchen"
    assert row["team_name"] == "Dishwash"
    assert row["role"] == "RELIEF_SEVADAR"
    assert row["in_seva_since"] == "01 Mar 2020"
    assert row["mobile"] == "0400123456"
    assert row["email"] == "worker@example.com"
    certs = row["certificates"]
    assert certs["Working With Children"]["id_number"] == "WWCC-99"
    assert certs["Working With Children"]["expiry_date"] == "2027-06-01"
    assert "Internal Only" not in certs
    assert certs["First Aid"] == {"id_number": None, "expiry_date": None}


def test_seva_report_filters_category_area_role(authz_client, session: Session) -> None:
    centre = _make_centre(session, "FLT")
    user = _make_user(session, "seva-flt")
    _assign(session, user, centre.id)
    et, cat, area, leaf = _taxonomy(session, centre.id, "F")
    other_leaf = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=et.id,
        parent_id=area.id,
        name="Prep",
        code="LEAF.PREP",
        depth=2,
    )
    session.add(other_leaf)
    session.flush()
    event = Event(centre_id=centre.id, event_type_id=et.id, name="Evt", is_active=True)
    session.add(event)
    session.flush()
    a = _make_sevadar(session, centre.id, "Alpha")
    b = _make_sevadar(session, centre.id, "Beta")
    session.add(
        Seva(
            sevadar_id=a.id,
            event_id=event.id,
            seva_area_id=leaf.id,
            role=SevaRole.RELIEF_SEVADAR,
            status=SevaStatus.ACTIVE,
        )
    )
    session.add(
        Seva(
            sevadar_id=b.id,
            event_id=event.id,
            seva_area_id=other_leaf.id,
            role=SevaRole.SEVADAR,
            status=SevaStatus.ACTIVE,
        )
    )
    session.commit()

    authz_client.set_user(user)
    by_leaf = authz_client.get(API, params={"centre_id": centre.id, "sub_area_id": leaf.id})
    assert by_leaf.status_code == 200
    assert by_leaf.json()["summary"]["row_count"] == 1
    assert by_leaf.json()["rows"][0]["first_name"] == "Alpha"

    by_role = authz_client.get(API, params={"centre_id": centre.id, "role": "SEVADAR"})
    assert by_role.status_code == 200
    assert by_role.json()["summary"]["row_count"] == 1
    assert by_role.json()["rows"][0]["first_name"] == "Beta"

    by_cat = authz_client.get(API, params={"centre_id": centre.id, "category_id": cat.id})
    assert by_cat.status_code == 200
    assert by_cat.json()["summary"]["row_count"] == 2

    wrong_cat = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=et.id,
        name="Other",
        code="CAT.OTHER",
        depth=0,
    )
    session.add(wrong_cat)
    session.commit()
    combined = authz_client.get(
        API,
        params={
            "centre_id": centre.id,
            "category_id": wrong_cat.id,
            "area_id": area.id,
            "sub_area_id": leaf.id,
        },
    )
    assert combined.status_code == 200
    assert combined.json()["summary"]["row_count"] == 0

    capped = authz_client.get(API, params={"centre_id": centre.id, "limit": 1})
    assert capped.status_code == 200
    assert capped.json()["summary"] == {
        "row_count": 1,
        "total_count": 2,
        "truncated": True,
        "centre_id": centre.id,
        "category_id": None,
        "area_id": None,
        "sub_area_id": None,
        "role": None,
        "event_id": None,
    }

    deleted = _make_sevadar(session, centre.id, "Deleted")
    deleted_sangat = session.get(Sangat, deleted.sangat_id)
    assert deleted_sangat is not None
    deleted_sangat.status = SangatStatus.INACTIVE
    session.add(deleted_sangat)
    session.add(
        Seva(
            sevadar_id=deleted.id,
            event_id=event.id,
            seva_area_id=leaf.id,
            status=SevaStatus.ACTIVE,
        )
    )
    session.commit()
    after_delete = authz_client.get(API, params={"centre_id": centre.id})
    assert after_delete.status_code == 200
    assert after_delete.json()["summary"]["total_count"] == 2


def test_export_dynamic_csv_checksum_and_formula_safety(authz_client, session: Session) -> None:
    centre = _make_centre(session, "CSV")
    user = _make_user(session, "seva-csv")
    _assign(session, user, centre.id)
    et, cat, area, leaf = _taxonomy(session, centre.id, "C")
    event = Event(centre_id=centre.id, event_type_id=et.id, name="=Evt", is_active=True)
    session.add(event)
    session.flush()
    sd = _make_sevadar(session, centre.id, "=Asha", last_name="Test", email="+x@ex.com")
    session.add(
        Seva(
            sevadar_id=sd.id,
            event_id=event.id,
            seva_area_id=leaf.id,
            status=SevaStatus.ACTIVE,
            start_date=date(2025, 3, 1),
        )
    )
    cert = CertificateType(centre_id=centre.id, name="First Aid", code="FA", show_on_report=True)
    session.add(cert)
    session.flush()
    session.add(
        SevadarCertificate(
            sevadar_id=sd.id,
            certificate_type_id=cert.id,
            id_number="=CMD",
            expiry_date=date(2028, 1, 2),
        )
    )
    session.commit()

    authz_client.set_user(user)
    resp = authz_client.get(
        EXPORT,
        params={"centre_id": centre.id, "event_id": event.id},
    )
    assert resp.status_code == 200, resp.text
    body = resp.content
    assert_no_uuid_in_download(resp)
    assert "X-Generation-Id" not in resp.headers
    assert resp.headers["X-Checksum-SHA256"] == hashlib.sha256(body).hexdigest()
    assert resp.headers["X-Classification"] == "TRANSIENT"
    text = body.decode("utf-8")
    assert_no_iso_stamp_in_header_rows(list(csv.reader(io.StringIO(text))))
    filter_line = next(line for line in text.splitlines() if line.startswith("# Filters"))
    assert "Generated at" not in filter_line
    header_keys = [line.split(",")[0] for line in text.splitlines() if line.startswith("# ")]
    assert "# Rows in file" in header_keys
    assert "# Total rows" in header_keys
    assert "# Row limit reached" in header_keys
    assert "Stream expires" not in filter_line
    assert_plain_words(list(csv.reader(io.StringIO(text))), heading_first_cell="S.No")
    reader = csv.reader(io.StringIO(text))
    rows = [r for r in reader if r and not r[0].startswith("#")]
    # Skip Centre/Date preamble rows — find header with S.No
    header_idx = next(i for i, r in enumerate(rows) if r and r[0] == "S.No")
    header = rows[header_idx]
    assert header[:13] == [
        "S.No",
        "Title",
        "First Name",
        "Last Name",
        "Centre",
        "Suburb",
        "Category",
        "Seva Area",
        "Team",
        "Role",
        "In seva since",
        "Mobile number",
        "Email address",
    ]
    assert "First Aid" in header
    assert "First Aid Expiry" in header
    data = rows[header_idx + 1]
    assert data[2].startswith("'") or not data[2].startswith("=")
    assert (data[header.index("Category")], data[header.index("Seva Area")]) == (
        "Property",
        "Kitchen",
    )
    assert "'=CMD" in text or data[header.index("First Aid")].startswith("'")
    assert centre.name in text
    assert event.name in text
    assert "Dishwash" in text
    for identifier in (centre.id, event.id, cat.id, area.id, leaf.id):
        assert identifier not in text
    assert data[header.index("First Aid Expiry")] == "02 Jan 2028"

    audits = session.exec(
        select(AuditLog).where(
            AuditLog.action == "reports.seva.export",
            AuditLog.created_by == user.id,
        )
    ).all()
    assert len(audits) == 1


def test_export_denied_without_export_perm(authz_client, session: Session) -> None:
    centre = _make_centre(session, "DN")
    admin = _make_user(session, "seva-dn-admin")
    _assign(session, admin, centre.id)
    et, _cat, _area, leaf = _taxonomy(session, centre.id, "D")
    event = Event(centre_id=centre.id, event_type_id=et.id, name="E", is_active=True)
    session.add(event)
    session.flush()
    sd = _make_sevadar(session, centre.id, "Denied")
    session.add(
        Seva(
            sevadar_id=sd.id,
            event_id=event.id,
            seva_area_id=leaf.id,
            status=SevaStatus.ACTIVE,
        )
    )
    session.commit()

    coord = _make_user(session, "seva-dn-coord")
    _assign(session, coord, centre.id, Role.COORDINATOR)
    authz_client.set_user(coord)
    assert authz_client.get(API, params={"centre_id": centre.id}).status_code == 200
    denied = authz_client.get(EXPORT, params={"centre_id": centre.id})
    assert denied.status_code == 403
    assert "Content-Disposition" not in denied.headers
    audits = session.exec(
        select(AuditLog).where(AuditLog.action == "reports.seva.export.denied")
    ).all()
    assert len(audits) >= 1


def test_export_generation_failure_is_audited(session: Session, monkeypatch) -> None:
    centre = _make_centre(session, "FAIL")
    user = _make_user(session, "seva-fail")
    _assign(session, user, centre.id)

    def fail(*args, **kwargs):
        raise RuntimeError("render failed")

    monkeypatch.setattr(seva_report_service, "build_seva_report", fail)
    with pytest.raises(RuntimeError, match="render failed"):
        seva_report_service.build_seva_export(
            session,
            actor_id=user.id,
            allowed_centres={centre.id},
            centre_id=centre.id,
            centre_id_for_audit=centre.id,
        )

    audits = session.exec(
        select(AuditLog).where(
            AuditLog.action == "reports.seva.export.failed",
            AuditLog.created_by == user.id,
        )
    ).all()
    assert len(audits) == 1
