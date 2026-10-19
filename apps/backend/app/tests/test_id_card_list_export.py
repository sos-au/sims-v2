"""Spec 10 EXP-06 — ID-card register changelist CSV export."""

from __future__ import annotations

import csv
import hashlib
import io

import pytest
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.id_card import IdCard
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.tests.export_assertions import assert_no_uuid_in_download

API = "/api/v1/id-cards/export"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _make_centre(session: Session, code: str = "IDC") -> Centre:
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


def _assign(
    session: Session, user: User, centre_id: str | None, role: Role = Role.CENTRE_ADMIN
) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def _make_sevadar(
    session: Session,
    centre_id: str,
    first_name: str,
    *,
    simsv1_sevadar_id: int | None = None,
) -> Sevadar:
    sangat = Sangat(
        centre_id=centre_id, first_name=first_name, last_name="Holder", gender=GenderEnum.FEMALE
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


def test_export_rows_filters_checksum_and_formula_safety(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    other = _make_centre(session, "OTH")
    user = _make_user(session, "exp06-admin")
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    alpha = _make_sevadar(session, centre.id, "=Asha", simsv1_sevadar_id=601)
    beta = _make_sevadar(session, centre.id, "Beta", simsv1_sevadar_id=602)
    other_sd = _make_sevadar(session, other.id, "Other", simsv1_sevadar_id=603)

    created_a = authz_client.post(
        "/api/v1/id-cards",
        json={
            "sevadar_id": alpha.id,
            "comments": "+note",
        },
    )
    assert created_a.status_code == 201, created_a.text

    created_b = authz_client.post(
        "/api/v1/id-cards",
        json={"sevadar_id": beta.id, "comments": "permanent card"},
    )
    assert created_b.status_code == 201, created_b.text

    # Issue other-centre card as a second admin so isolation is real.
    other_admin = _make_user(session, "exp06-other")
    _assign(session, other_admin, other.id)
    authz_client.set_user(other_admin)
    created_o = authz_client.post(
        "/api/v1/id-cards",
        json={"sevadar_id": other_sd.id},
    )
    assert created_o.status_code == 201, created_o.text

    beta_record = session.get(Sevadar, beta.id)
    assert beta_record is not None
    beta_record.simsv1_sevadar_id = None
    session.add(beta_record)
    alpha_card = session.get(IdCard, created_a.json()["id"])
    assert alpha_card is not None
    alpha_card.card_code = alpha_card.id
    alpha_card.replaces_id = alpha_card.id
    beta_card = session.get(IdCard, created_b.json()["id"])
    assert beta_card is not None
    beta_card.card_code = "IDC-0123456789ab"
    beta_card.replaces_id = beta_card.id
    session.add(alpha_card)
    session.add(beta_card)
    session.commit()
    authz_client.set_user(user)
    resp = authz_client.get(API, params={"centre_id": centre.id})
    assert resp.status_code == 200, resp.text
    assert_no_uuid_in_download(resp)
    body = resp.content
    assert resp.headers["X-Checksum-SHA256"] == hashlib.sha256(body).hexdigest()
    assert resp.headers["X-Classification"] == "TRANSIENT"
    assert "id_card_list.csv" in resp.headers.get("Content-Disposition", "")

    text = body.decode("utf-8")
    reader = csv.reader(io.StringIO(text))
    all_rows = list(reader)
    assert all_rows[0][0].startswith("# SIMS")
    data_rows = [r for r in all_rows if r and not str(r[0]).startswith("#")]
    header_idx = next(i for i, r in enumerate(data_rows) if r and r[0] == "Card Code")
    assert data_rows[header_idx][:7] == [
        "Card Code",
        "Sevadar ID",
        "SIMSv1_Sevadar_ID",
        "SIMSv1_Card_ID",
        "First Name",
        "Last Name",
        "Centre",
    ]
    assert "Replaces Card Code" in data_rows[header_idx]
    assert "Replaced By Card Code" in data_rows[header_idx]
    assert "Card ID" not in data_rows[header_idx]
    rows = data_rows[header_idx + 1 :]
    assert len(rows) == 2
    by_name = {r[4]: r for r in rows}
    assert by_name["'=Asha"][0] == "IDC-SVD-IDC-000001"
    assert by_name["'=Asha"][6] == centre.name
    assert by_name["'=Asha"][7] == "DRAFT"
    assert by_name["'=Asha"][12] == "IDC-SVD-IDC-000001"
    assert by_name["'=Asha"][14] == "'+note"
    assert by_name["Beta"][0] == "IDC-SVD-IDC-000002"
    assert by_name["Beta"][1] == "SVD-IDC-000002"
    assert by_name["Beta"][12] == "IDC-SVD-IDC-000002"
    assert by_name["Beta"][14] == "permanent card"
    assert "Expires" not in data_rows[header_idx]
    assert other_sd.id not in {r[1] for r in rows}

    audits = session.exec(select(AuditLog).where(AuditLog.action == "id_cards.export")).all()
    assert len(audits) == 1
    assert audits[0].new_value is not None
    assert "'rows': 2" in audits[0].new_value


def test_export_denied_without_permission(authz_client, session: Session) -> None:
    centre = _make_centre(session, "DEN")
    user = _make_user(session, "exp06-viewer")
    _assign(session, user, centre.id, role=Role.VIEWER)

    authz_client.set_user(user)
    resp = authz_client.get(API, params={"centre_id": centre.id})
    assert resp.status_code == 403
    denied = session.exec(select(AuditLog).where(AuditLog.action == "id_cards.export.denied")).all()
    assert len(denied) >= 1


def test_export_national_scope_without_filters(authz_client, session: Session) -> None:
    """Issue 278: "All" centres with no filters must not build an empty WHERE."""
    centres = [_make_centre(session, "NA1"), _make_centre(session, "NA2")]
    for i, centre in enumerate(centres):
        admin = _make_user(session, f"exp06-admin-{centre.code.lower()}")
        _assign(session, admin, centre.id)
        authz_client.set_user(admin)
        sd = _make_sevadar(session, centre.id, centre.code, simsv1_sevadar_id=701 + i)
        created = authz_client.post("/api/v1/id-cards", json={"sevadar_id": sd.id})
        assert created.status_code == 201, created.text

    national = _make_user(session, "exp06-national")
    _assign(session, national, None, Role.NATIONAL_ADMIN)
    authz_client.set_user(national)

    resp = authz_client.get(API)
    assert resp.status_code == 200, resp.text
    assert_no_uuid_in_download(resp)
    data_rows = [
        r
        for r in csv.reader(io.StringIO(resp.content.decode("utf-8")))
        if r and not str(r[0]).startswith("#")
    ]
    header_idx = next(i for i, r in enumerate(data_rows) if r[0] == "Card Code")
    rows = data_rows[header_idx + 1 :]
    assert sorted(r[6] for r in rows) == sorted(c.name for c in centres)
