"""Spec 10 EXP-02 — Person (Sangat) changelist CSV export."""

from __future__ import annotations

import csv
import hashlib
import io
import json

import pytest
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.family_household import create_family, link_sangat_to_family
from app.tests.export_assertions import assert_no_uuid_in_download, assert_plain_words

API = "/api/v1/sangat/export"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _make_centre(session: Session, code: str = "SXP") -> Centre:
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


def _make_sangat(
    session: Session,
    centre_id: str,
    first_name: str,
    *,
    last_name: str = "Person",
    mobile: str = "0400111222",
    email: str = "person@example.com",
    gender: GenderEnum = GenderEnum.FEMALE,
    as_sevadar: bool = False,
    simsv1_sevadar_id: int | None = None,
) -> Sangat:
    sangat = Sangat(
        centre_id=centre_id,
        first_name=first_name,
        last_name=last_name,
        mobile=mobile,
        gender=gender,
    )
    session.add(sangat)
    session.flush()
    if as_sevadar:
        session.add(
            Sevadar(
                sangat_id=sangat.id,
                status=SevadarStatus.ACTIVE,
                email=email,
                birth_year=1990,
                simsv1_sevadar_id=simsv1_sevadar_id,
            )
        )
    session.commit()
    session.refresh(sangat)
    return sangat


def test_export_rows_filters_checksum_and_formula_safety(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    other = _make_centre(session, "OTH")
    user = _make_user(session, "exp02-admin")
    _assign(session, user, centre.id)

    alpha = _make_sangat(
        session,
        centre.id,
        "=Asha",
        email="+x@ex.com",
        as_sevadar=True,
        simsv1_sevadar_id=421,
    )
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
    _make_sangat(session, centre.id, "Beta", as_sevadar=False)
    _make_sangat(session, other.id, "Other")
    session.commit()

    authz_client.set_user(user)
    resp = authz_client.get(API, params={"centre_id": centre.id, "filter": "sevadars"})
    assert resp.status_code == 200, resp.text
    body = resp.content
    assert_no_uuid_in_download(resp)
    assert "Melbourne Regional Centre" in resp.text or centre.name in resp.text
    assert centre.id not in resp.text
    assert "x-generation-id" not in resp.headers
    scope = json.loads(resp.headers["X-Filter-Scope"])
    assert scope["centres"] == [centre.name]
    assert scope["selected_centre"] == centre.name
    assert "allowed_centres" not in scope
    assert "centre_id" not in scope
    assert resp.headers["X-Checksum-SHA256"] == hashlib.sha256(body).hexdigest()
    assert resp.headers["X-Classification"] == "TRANSIENT"
    assert "sangat_list.csv" in resp.headers.get("Content-Disposition", "")

    text = body.decode("utf-8")
    reader = csv.reader(io.StringIO(text))
    all_rows = list(reader)
    assert_plain_words(all_rows, heading_first_cell="Sangat ID")
    assert all_rows[0][0].startswith("# SIMS")
    data_rows = [r for r in all_rows if r and not str(r[0]).startswith("#")]
    header_idx = next(i for i, r in enumerate(data_rows) if r and r[0] == "Sangat ID")
    header = data_rows[header_idx]
    assert header == [
        "Sangat ID",
        "First Name",
        "Last Name",
        "Gender",
        "Age",
        "Mobile",
        "Email",
        "Status",
        "Centre",
        "Suburb",
        "Family ID",
        "Is Sevadar",
        "Seva Area",
        "Sevadar ID",
        "On waitlist",
    ]
    rows = data_rows[header_idx + 1 :]
    assert len(rows) == 1
    assert rows[0][0] == "Unavailable"
    assert alpha.id not in text
    assert rows[0][1] == "'=Asha"
    assert rows[0][6] == "'+x@ex.com"
    assert rows[0][8] == centre.name
    assert rows[0][9] == "Footscray"
    assert rows[0][13] == "#421"

    audits = session.exec(select(AuditLog).where(AuditLog.action == "sangat.export")).all()
    assert len(audits) == 1
    assert audits[0].new_value is not None
    assert "'rows': 1" in audits[0].new_value


def test_export_denied_without_permission(authz_client, session: Session) -> None:
    centre = _make_centre(session, "DEN")
    user = _make_user(session, "exp02-viewer")
    _assign(session, user, centre.id, role=Role.VIEWER)
    _make_sangat(session, centre.id, "View")

    authz_client.set_user(user)
    resp = authz_client.get(API, params={"centre_id": centre.id})
    assert resp.status_code == 403
    denied = session.exec(select(AuditLog).where(AuditLog.action == "sangat.export.denied")).all()
    assert len(denied) >= 1
