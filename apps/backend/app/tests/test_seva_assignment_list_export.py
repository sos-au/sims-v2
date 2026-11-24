"""Spec 10 EXP-05 — Seva assignment changelist CSV export."""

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
from app.tests.export_assertions import assert_no_uuid_in_download, assert_plain_words

API = "/api/v1/seva/export"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _make_centre(session: Session, code: str = "SAX") -> Centre:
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
    simsv1_sevadar_id: int | None = None,
    card_id: str | None = None,
) -> Sevadar:
    sangat = Sangat(
        centre_id=centre_id,
        first_name=first_name,
        last_name=last_name,
        mobile="0400123456",
        email="worker@example.com",
        gender=GenderEnum.FEMALE,
        birth_year=1985,
    )
    session.add(sangat)
    session.flush()
    sd = Sevadar(
        sangat_id=sangat.id,
        status=SevadarStatus.ACTIVE,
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
    user = _make_user(session, "exp05-admin")
    _assign(session, user, centre.id)

    et = EventType(code="ET-SAX", name="Regular")
    cat = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=et.id,
        name="Property",
        code="CAT.SAX",
        depth=0,
    )
    area = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=et.id,
        parent_id=cat.id,
        name="Kitchen",
        code="AREA.SAX",
        depth=1,
    )
    leaf = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=et.id,
        parent_id=area.id,
        name="Dishwash",
        code="LEAF.SAX",
        depth=2,
    )
    session.add_all([et, cat, area, leaf])
    session.flush()
    event = Event(centre_id=centre.id, event_type_id=et.id, name="Weekly", is_active=True)
    session.add(event)
    session.flush()

    alpha = _make_sevadar(session, centre.id, "=Asha", last_name="Alpha", simsv1_sevadar_id=501)
    beta = _make_sevadar(session, centre.id, "Beta", last_name="Closed", card_id="3000425")
    other_sd = _make_sevadar(session, other.id, "Other", last_name="Centre")

    session.add(
        Seva(
            sevadar_id=alpha.id,
            event_id=event.id,
            seva_area_id=leaf.id,
            role=SevaRole.RELIEF_SEVADAR,
            status=SevaStatus.ACTIVE,
            start_date=date(2024, 1, 10),
            comments="+note",
        )
    )
    session.add(
        Seva(
            sevadar_id=beta.id,
            event_id=event.id,
            seva_area_id=leaf.id,
            role=SevaRole.SEVADAR,
            status=SevaStatus.CLOSED,
            start_date=date(2023, 6, 1),
            end_date=date(2024, 1, 1),
        )
    )
    other_et = EventType(code="ET-OTH", name="Other")
    other_leaf = SevaArea(
        parent_centre_id=other.id,
        event_type_id=other_et.id,
        name="Misc",
        code="LEAF.OTH",
        depth=0,
    )
    session.add_all([other_et, other_leaf])
    session.flush()
    other_event = Event(
        centre_id=other.id, event_type_id=other_et.id, name="Other weekly", is_active=True
    )
    session.add(other_event)
    session.flush()
    session.add(
        Seva(
            sevadar_id=other_sd.id,
            event_id=other_event.id,
            seva_area_id=other_leaf.id,
            role=SevaRole.SEVADAR,
            status=SevaStatus.ACTIVE,
        )
    )
    session.commit()

    authz_client.set_user(user)
    resp = authz_client.get(API, params={"centre_id": centre.id})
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
    assert "event_id" not in scope
    assert resp.headers["X-Checksum-SHA256"] == hashlib.sha256(body).hexdigest()
    assert resp.headers["X-Classification"] == "TRANSIENT"
    assert "seva_assignment_list.csv" in resp.headers.get("Content-Disposition", "")

    text = body.decode("utf-8")
    reader = csv.reader(io.StringIO(text))
    all_rows = list(reader)
    assert_plain_words(all_rows, heading_first_cell="Sevadar ID")
    assert all_rows[0][0].startswith("# SIMS")
    data_rows = [r for r in all_rows if r and not str(r[0]).startswith("# ")]
    header_idx = next(i for i, r in enumerate(data_rows) if r and r[0] == "Sevadar ID")
    assert data_rows[header_idx][:6] == [
        "Sevadar ID",
        "SIMS v1 Sevadar ID",
        "Card ID",
        "First Name",
        "Last Name",
        "Centre",
    ]
    rows = data_rows[header_idx + 1 :]
    assert len(rows) == 2
    by_name = {r[3]: r for r in rows}
    assert by_name["'=Asha"][6].upper() == "PROPERTY"
    assert by_name["'=Asha"][7].upper() == "KITCHEN"
    assert by_name["'=Asha"][8] == "Dishwash"
    assert by_name["'=Asha"][9] == "Relief sevadar"
    assert by_name["'=Asha"][10] == "Active"
    assert by_name["'=Asha"][13] == "Weekly"
    assert by_name["'=Asha"][14] == "'+note"
    assert by_name["Beta"][10] == "Closed"
    assert by_name["Beta"][2] == "3000425"

    audits = session.exec(select(AuditLog).where(AuditLog.action == "seva.export")).all()
    assert len(audits) == 1
    assert audits[0].new_value is not None
    assert "'rows': 2" in audits[0].new_value


def test_export_denied_without_permission(authz_client, session: Session) -> None:
    centre = _make_centre(session, "DEN")
    user = _make_user(session, "exp05-viewer")
    _assign(session, user, centre.id, role=Role.VIEWER)

    authz_client.set_user(user)
    resp = authz_client.get(API, params={"centre_id": centre.id})
    assert resp.status_code == 403
    denied = session.exec(select(AuditLog).where(AuditLog.action == "seva.export.denied")).all()
    assert len(denied) >= 1
