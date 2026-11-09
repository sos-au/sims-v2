"""Spec 10 EXP-01 — Sevadar changelist CSV export."""

from __future__ import annotations

import csv
import hashlib
import io
import json
from datetime import date

import pytest
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.seva import Seva, SevaRole, SevaStatus
from app.models.seva_area import Event, EventType, SevaArea
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.tests.export_assertions import (
    assert_no_iso_stamp_in_header_rows,
    assert_no_uuid_in_download,
    assert_plain_words,
)

API = "/api/v1/sevadars/export"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _make_centre(session: Session, code: str = "EXP") -> Centre:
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


def _make_sevadar(
    session: Session,
    centre_id: str,
    first_name: str,
    *,
    last_name: str = "Worker",
    mobile: str = "0400123456",
    email: str = "worker@example.com",
    gender: GenderEnum = GenderEnum.FEMALE,
    status: SevadarStatus = SevadarStatus.ACTIVE,
    simsv1_sevadar_id: int | None = None,
    card_id: str | None = None,
) -> Sevadar:
    sangat = Sangat(
        centre_id=centre_id,
        first_name=first_name,
        last_name=last_name,
        mobile=mobile,
        gender=gender,
    )
    session.add(sangat)
    session.flush()
    sd = Sevadar(
        sangat_id=sangat.id,
        email=email,
        status=status,
        birth_year=1985,
        simsv1_sevadar_id=simsv1_sevadar_id,
        card_id=card_id,
    )
    session.add(sd)
    session.commit()
    session.refresh(sd)
    return sd


def test_export_rows_filters_checksum_and_formula_safety(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    other = _make_centre(session, "OTH")
    user = _make_user(session, "exp01-admin")
    _assign(session, user, centre.id)

    et = EventType(code="ET-EXP", name="Regular")
    cat = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=et.id,
        name="Property",
        code="CAT.EXP",
        depth=0,
    )
    area = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=et.id,
        parent_id=cat.id,
        name="Kitchen",
        code="AREA.EXP",
        depth=1,
    )
    leaf = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=et.id,
        parent_id=area.id,
        name="Dishwash",
        code="LEAF.EXP",
        depth=2,
    )
    session.add_all([et, cat, area, leaf])
    session.flush()
    event = Event(centre_id=centre.id, event_type_id=et.id, name="Weekly", is_active=True)
    session.add(event)
    session.flush()

    alpha = _make_sevadar(
        session,
        centre.id,
        "=Asha",
        last_name="Alpha",
        email="+x@ex.com",
        simsv1_sevadar_id=101,
        card_id="3000425",
    )
    beta = _make_sevadar(
        session, centre.id, "Beta", last_name="Inactive", status=SevadarStatus.ON_BREAK
    )
    _make_sevadar(session, other.id, "Other", last_name="Centre")
    session.add(
        Seva(
            sevadar_id=alpha.id,
            event_id=event.id,
            seva_area_id=leaf.id,
            role=SevaRole.RELIEF_SEVADAR,
            status=SevaStatus.ACTIVE,
        )
    )
    session.commit()

    authz_client.set_user(user)
    resp = authz_client.get(API, params={"centre_id": centre.id, "status": "Active"})
    assert resp.status_code == 200, resp.text
    body = resp.content
    assert_no_uuid_in_download(resp)
    assert centre.name in resp.text
    assert centre.id not in resp.text
    assert "x-generation-id" not in resp.headers
    scope = json.loads(resp.headers["X-Filter-Scope"])
    assert scope["centres"] == [centre.name]
    assert scope["selected_centre"] == centre.name
    assert "allowed_centres" not in scope
    assert "centre_id" not in scope
    assert "seva_area_id" not in scope
    assert scope["seva_area"] is None
    assert resp.headers["X-Checksum-SHA256"] == hashlib.sha256(body).hexdigest()
    assert resp.headers["X-Classification"] == "TRANSIENT"
    assert "sevadar_list.csv" in resp.headers.get("Content-Disposition", "")

    text = body.decode("utf-8")
    reader = csv.reader(io.StringIO(text))
    all_rows = list(reader)
    assert_plain_words(all_rows, heading_first_cell="SIMS v1 Sevadar ID")
    assert all_rows[0][0].startswith("# SIMS")
    data_rows = [r for r in all_rows if r and not str(r[0]).startswith("#")]
    header_idx = next(i for i, r in enumerate(data_rows) if r and r[0] == "SIMS v1 Sevadar ID")
    header = data_rows[header_idx]
    assert header == [
        "SIMS v1 Sevadar ID",
        "Card ID",
        "First Name",
        "Last Name",
        "Gender",
        "Mobile",
        "Email",
        "Status",
        "Role",
        "Centre",
        "Category",
        "Seva Area",
        "Sub-area",
        "In seva since",
        "Initiated",
        "Sevadar ID",
    ]
    rows = data_rows[header_idx + 1 :]
    assert len(rows) == 1
    assert rows[0][2] == "'=Asha"
    assert rows[0][6] == "'+x@ex.com"
    assert rows[0][0] == "101"
    assert rows[0][1] == "3000425"
    assert rows[0][9] == centre.name
    assert rows[0][10].upper() == "PROPERTY"
    assert rows[0][11].upper() == "KITCHEN"
    assert rows[0][12] == "Dishwash"
    assert rows[0][8] == "Relief sevadar"
    assert beta.id not in {r[-1] for r in rows}

    audits = session.exec(select(AuditLog).where(AuditLog.action == "sevadar.export")).all()
    assert len(audits) == 1
    assert audits[0].new_value is not None
    assert "'rows': 1" in audits[0].new_value


def test_export_denied_without_permission(authz_client, session: Session) -> None:
    centre = _make_centre(session, "DEN")
    user = _make_user(session, "exp01-viewer")
    _assign(session, user, centre.id, role=Role.VIEWER)
    _make_sevadar(session, centre.id, "View")

    authz_client.set_user(user)
    resp = authz_client.get(API, params={"centre_id": centre.id})
    assert resp.status_code == 403
    denied = session.exec(select(AuditLog).where(AuditLog.action == "sevadar.export.denied")).all()
    assert len(denied) >= 1


def test_sevadar_list_writes_in_seva_since_as_a_written_date(
    authz_client, session: Session
) -> None:
    centre = _make_centre(session, "DTE")
    user = _make_user(session, "exp01-dates")
    _assign(session, user, centre.id)
    sd = _make_sevadar(session, centre.id, "Dated", simsv1_sevadar_id=301)
    sd.seva_continuous_start_date = date(2019, 8, 2)
    session.add(sd)
    session.commit()

    authz_client.set_user(user)
    resp = authz_client.get(API, params={"centre_id": centre.id})

    assert resp.status_code == 200, resp.text
    rows = list(csv.reader(io.StringIO(resp.text)))
    header_idx = next(i for i, r in enumerate(rows) if r and r[0] == "SIMS v1 Sevadar ID")
    data = dict(zip(rows[header_idx], rows[header_idx + 1], strict=True))
    assert data["In seva since"] == "02 Aug 2019"
    assert any(r and r[0] == "# Generated" for r in rows)
    assert_no_iso_stamp_in_header_rows(rows)
    filters = next(r for r in rows if r and r[0] == "# Filters")
    assert not filters[1].startswith("Centres: ")
    assert f"Centre: {centre.name}" in filters[1]
    assert "Row limit: 10000" in filters[1]
