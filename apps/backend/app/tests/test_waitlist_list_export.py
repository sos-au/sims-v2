"""Spec 10 EXP-04 — Waitlist changelist CSV export."""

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
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.models.waitlist import WaitlistEntry, WaitlistStatus, WaitlistType
from app.services.family_household import create_family, link_sangat_to_family
from app.tests.export_assertions import assert_no_uuid_in_download, assert_plain_words

API = "/api/v1/waitlist/export"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _make_centre(session: Session, code: str = "WXP") -> Centre:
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


def _make_sangat(session: Session, centre_id: str, first_name: str) -> Sangat:
    sangat = Sangat(
        centre_id=centre_id,
        first_name=first_name,
        last_name="Waiter",
        mobile="0400333444",
        gender=GenderEnum.FEMALE,
        birth_year=1991,
        email="wait@example.com",
    )
    session.add(sangat)
    session.commit()
    session.refresh(sangat)
    return sangat


def test_export_rows_filters_checksum_and_formula_safety(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    other = _make_centre(session, "OTH")
    user = _make_user(session, "exp04-admin")
    _assign(session, user, centre.id)
    _assign(session, user, other.id)
    wl_type = session.exec(select(WaitlistType).where(WaitlistType.code == "SATSANG")).first()
    if wl_type is None:
        wl_type = WaitlistType(code="SATSANG", name="Satsang")
        session.add(wl_type)
        session.commit()
        session.refresh(wl_type)
    caller = _make_user(session, "amelia-caller")
    caller.first_name = "Amelia"
    caller.last_name = "Caller"
    session.add(caller)
    session.commit()

    alpha = _make_sangat(session, centre.id, "=Asha")
    family_id = create_family(
        session, centre_id=centre.id, suburb="Footscray", state="VIC", actor_id=user.id
    )
    link_sangat_to_family(
        session,
        sangat_id=alpha.id,
        family_id=family_id,
        actor_id=user.id,
        centre_id=centre.id,
    )
    beta = _make_sangat(session, centre.id, "Beta")
    other_person = _make_sangat(session, other.id, "Other")

    session.add(
        WaitlistEntry(
            sangat_id=alpha.id,
            waitlist_type_id=wl_type.id,
            centre_id=centre.id,
            position=10,
            status=WaitlistStatus.WAITING,
            original_waitlisted_at=date(2024, 1, 15),
            notes="+call",
            wednesday_available=True,
            is_available=True,
            assigned_caller_id=caller.id,
        )
    )
    session.add(
        WaitlistEntry(
            sangat_id=beta.id,
            waitlist_type_id=wl_type.id,
            centre_id=centre.id,
            position=20,
            status=WaitlistStatus.REMOVED,
            original_waitlisted_at=date(2023, 5, 1),
        )
    )
    session.add(
        WaitlistEntry(
            sangat_id=other_person.id,
            waitlist_type_id=wl_type.id,
            centre_id=other.id,
            position=1,
            status=WaitlistStatus.WAITING,
            original_waitlisted_at=date(2024, 2, 1),
        )
    )
    session.commit()

    authz_client.set_user(user)
    resp = authz_client.get(
        API,
        params={
            "centre_id": centre.id,
            "waitlist_type_id": wl_type.id,
            "assigned_caller_id": caller.id,
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.content
    assert_no_uuid_in_download(resp)
    assert centre.name in resp.text
    assert centre.id not in resp.text
    assert "x-generation-id" not in resp.headers
    scope = json.loads(resp.headers["X-Filter-Scope"])
    assert scope["centres"] == [centre.name]
    assert scope["selected_centre"] == centre.name
    assert scope["waitlist_type"] == "Satsang"
    assert scope["assigned_caller"] == "Amelia Caller"
    assert "waitlist_type_id" not in scope
    assert "assigned_caller_id" not in scope
    assert "allowed_centres" not in scope
    assert "centre_id" not in scope
    assert resp.headers["X-Checksum-SHA256"] == hashlib.sha256(body).hexdigest()
    assert resp.headers["X-Classification"] == "TRANSIENT"
    assert "waitlist_list.csv" in resp.headers.get("Content-Disposition", "")

    text = body.decode("utf-8")
    reader = csv.reader(io.StringIO(text))
    all_rows = list(reader)
    assert_plain_words(all_rows, heading_first_cell="Queue #")
    assert all_rows[0][0].startswith("# SIMS")
    data_rows = [r for r in all_rows if r and not str(r[0]).startswith("#")]
    header_idx = next(i for i, r in enumerate(data_rows) if r and r[0] == "Queue #")
    assert data_rows[header_idx][0:6] == [
        "Queue #",
        "Sangat ID",
        "First Name",
        "Last Name",
        "Gender",
        "Birth Year",
    ]
    assert "Entry ID" not in data_rows[header_idx]
    rows = data_rows[header_idx + 1 :]
    assert len(rows) == 1
    assert rows[0][2] == "'=Asha"
    assert rows[0][6] == "Footscray"
    assert rows[0][7] == centre.name
    assert rows[0][8] == "Waiting"
    assert rows[0][4] in {"Female", "Male"}
    assert rows[0][16] == "'+call"

    audits = session.exec(select(AuditLog).where(AuditLog.action == "waitlist.export")).all()
    assert len(audits) == 1
    assert audits[0].new_value is not None
    assert "'rows': 1" in audits[0].new_value


def test_export_denied_without_permission(authz_client, session: Session) -> None:
    centre = _make_centre(session, "DEN")
    user = _make_user(session, "exp04-viewer")
    _assign(session, user, centre.id, role=Role.VIEWER)

    authz_client.set_user(user)
    resp = authz_client.get(API, params={"centre_id": centre.id})
    assert resp.status_code == 403
    denied = session.exec(select(AuditLog).where(AuditLog.action == "waitlist.export.denied")).all()
    assert len(denied) >= 1
