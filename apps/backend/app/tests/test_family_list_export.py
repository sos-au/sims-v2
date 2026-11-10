"""Spec 10 EXP-03 — Family (household) changelist CSV export."""

from __future__ import annotations

import csv
import hashlib
import io
import json

import pytest
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.family import Family, FamilySangat
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat, SangatStatus
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.family_household import create_family, link_sangat_to_family
from app.tests.export_assertions import assert_no_uuid_in_download, assert_plain_words

API = "/api/v1/families/export"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _make_centre(session: Session, code: str = "FXP") -> Centre:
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
    as_sevadar: bool = False,
) -> Sangat:
    sangat = Sangat(
        centre_id=centre_id,
        first_name=first_name,
        last_name="Person",
        mobile="0400111222",
        gender=GenderEnum.FEMALE,
    )
    session.add(sangat)
    session.flush()
    if as_sevadar:
        session.add(Sevadar(sangat_id=sangat.id, status=SevadarStatus.ACTIVE, birth_year=1990))
    session.commit()
    session.refresh(sangat)
    return sangat


def test_export_rows_filters_checksum_and_formula_safety(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    other = _make_centre(session, "OTH")
    user = _make_user(session, "exp03-admin")
    _assign(session, user, centre.id)
    _assign(session, user, other.id)

    alpha = _make_sangat(session, centre.id, "=Asha", as_sevadar=True)
    beta = _make_sangat(session, centre.id, "Beta")
    formula_family = Family(
        centre_id=centre.id,
        suburb="=Footscray",
        state="VIC",
        created_by=user.id,
        updated_by=user.id,
        comments="+note",
    )
    session.add(formula_family)
    session.commit()
    session.refresh(formula_family)
    family_id = formula_family.id
    link_sangat_to_family(
        session,
        sangat_id=alpha.id,
        family_id=family_id,
        actor_id=user.id,
        centre_id=centre.id,
    )
    link_sangat_to_family(
        session,
        sangat_id=beta.id,
        family_id=family_id,
        actor_id=user.id,
        centre_id=centre.id,
    )
    other_family = create_family(
        session, centre_id=other.id, suburb="Elsewhere", state="NSW", actor_id=user.id
    )
    other_person = _make_sangat(session, other.id, "Other")
    link_sangat_to_family(
        session,
        sangat_id=other_person.id,
        family_id=other_family,
        actor_id=user.id,
        centre_id=other.id,
    )
    session.commit()

    authz_client.set_user(user)
    resp = authz_client.get(API, params={"centre_id": centre.id, "search": "Foot"})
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
    assert resp.headers["X-Checksum-SHA256"] == hashlib.sha256(body).hexdigest()
    assert resp.headers["X-Classification"] == "TRANSIENT"
    assert "family_list.csv" in resp.headers.get("Content-Disposition", "")

    text = body.decode("utf-8")
    reader = csv.reader(io.StringIO(text))
    all_rows = list(reader)
    assert_plain_words(all_rows, heading_first_cell="Family ID")
    assert all_rows[0][0].startswith("# SIMS")
    data_rows = [r for r in all_rows if r and not str(r[0]).startswith("#")]
    header_idx = next(i for i, r in enumerate(data_rows) if r and r[0] == "Family ID")
    assert data_rows[header_idx] == [
        "Family ID",
        "Suburb",
        "State",
        "Postcode",
        "Centre",
        "Sangat Count",
        "Sevadar Count",
        "Members",
        "Comments",
    ]
    rows = data_rows[header_idx + 1 :]
    assert len(rows) == 1
    assert rows[0][0] == "Unavailable"
    assert family_id not in text
    assert rows[0][1] == "'=Footscray"
    assert rows[0][4] == centre.name
    assert rows[0][5] == "2"
    assert rows[0][6] == "1"
    assert "(Sevadar)" in rows[0][7]
    assert rows[0][8] == "'+note"

    audits = session.exec(select(AuditLog).where(AuditLog.action == "family.export")).all()
    assert len(audits) == 1
    assert audits[0].new_value is not None
    assert "'rows': 1" in audits[0].new_value


def test_export_includes_sangat_member_comments(authz_client, session: Session) -> None:
    centre = _make_centre(session, "CMT")
    user = _make_user(session, "exp03-member-comments")
    _assign(session, user, centre.id)

    alpha = _make_sangat(session, centre.id, "Asha")
    alpha.comments = "Needs follow-up"
    beta = _make_sangat(session, centre.id, "Beta")
    family_id = create_family(
        session,
        centre_id=centre.id,
        suburb="Footscray",
        state="VIC",
        actor_id=user.id,
    )
    link_sangat_to_family(
        session,
        sangat_id=alpha.id,
        family_id=family_id,
        actor_id=user.id,
        centre_id=centre.id,
    )
    link_sangat_to_family(
        session,
        sangat_id=beta.id,
        family_id=family_id,
        actor_id=user.id,
        centre_id=centre.id,
    )
    session.commit()

    authz_client.set_user(user)
    resp = authz_client.get(API, params={"centre_id": centre.id, "search": "Foot"})
    assert resp.status_code == 200, resp.text
    assert_no_uuid_in_download(resp)
    assert centre.name in resp.text
    assert centre.id not in resp.text
    assert "x-generation-id" not in resp.headers

    rows = [row for row in csv.reader(io.StringIO(resp.text)) if row and not row[0].startswith("#")]
    header_idx = next(i for i, row in enumerate(rows) if row[0] == "Family ID")
    assert rows[header_idx + 1][8] == "Asha Person: Needs follow-up"


def test_export_denied_without_permission(authz_client, session: Session) -> None:
    centre = _make_centre(session, "DEN")
    user = _make_user(session, "exp03-viewer")
    _assign(session, user, centre.id, role=Role.VIEWER)
    create_family(session, centre_id=centre.id, suburb="Only", state="VIC", actor_id=user.id)
    session.commit()

    authz_client.set_user(user)
    resp = authz_client.get(API, params={"centre_id": centre.id})
    assert resp.status_code == 403
    denied = session.exec(select(AuditLog).where(AuditLog.action == "family.export.denied")).all()
    assert len(denied) >= 1


def test_export_rows_match_active_member_name(authz_client, session: Session) -> None:
    centre = _make_centre(session, "MNM")
    other_centre = _make_centre(session, "OUT")
    user = _make_user(session, "exp03-member-search")
    _assign(session, user, centre.id)
    family_id = create_family(
        session,
        centre_id=centre.id,
        suburb="Elsewhere",
        state="VIC",
        actor_id=user.id,
    )
    member = _make_sangat(session, centre.id, "Asha")
    deleted = _make_sangat(session, centre.id, "Deleted")
    deleted.status = SangatStatus.INACTIVE
    foreign = _make_sangat(session, other_centre.id, "Foreign")
    link_sangat_to_family(
        session,
        sangat_id=member.id,
        family_id=family_id,
        actor_id=user.id,
        centre_id=centre.id,
    )
    session.add(FamilySangat(family_id=family_id, sangat_id=deleted.id))
    session.add(FamilySangat(family_id=family_id, sangat_id=foreign.id))
    session.commit()

    authz_client.set_user(user)
    resp = authz_client.get(API, params={"centre_id": centre.id, "search": "Asha Person"})

    assert resp.status_code == 200, resp.text
    assert_no_uuid_in_download(resp)
    assert centre.name in resp.text
    assert centre.id not in resp.text
    assert "x-generation-id" not in resp.headers
    rows = [row for row in csv.reader(io.StringIO(resp.text)) if row and not row[0].startswith("#")]
    header_idx = next(i for i, row in enumerate(rows) if row[0] == "Family ID")
    assert rows[header_idx + 1] == [
        "Unavailable",
        "Elsewhere",
        "VIC",
        "3000",
        centre.name,
        "1",
        "0",
        "Asha Person",
        "",
    ]
