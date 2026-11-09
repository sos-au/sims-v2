"""Spec 10 EXP-06 — ID-card register changelist CSV export."""

from __future__ import annotations

import csv
import hashlib
import io
from datetime import UTC, datetime

import pytest
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.id_card import IdCard, IdCardHandoverTo, IdCardStatus
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.tests.card_helpers import make_sevadar_with_card
from app.tests.export_assertions import (
    assert_no_iso_stamp_in_header_rows,
    assert_no_uuid_in_download,
)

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

    alpha, alpha_made = make_sevadar_with_card(
        session, centre, first_name="=Asha", simsv1_sevadar_id=601
    )
    beta, beta_made = make_sevadar_with_card(
        session, centre, first_name="Beta", simsv1_sevadar_id=602
    )
    other_sd, _ = make_sevadar_with_card(session, other, first_name="Other", simsv1_sevadar_id=603)
    alpha_made.comments = "+note"
    beta_made.comments = "permanent card"
    session.add_all([alpha_made, beta_made])
    session.commit()
    created_a_id = alpha_made.id
    created_b_id = beta_made.id

    beta_record = session.get(Sevadar, beta.id)
    assert beta_record is not None
    beta_record.simsv1_sevadar_id = None
    beta_record.card_id = "3000425"
    session.add(beta_record)
    alpha_card = session.get(IdCard, created_a_id)
    assert alpha_card is not None
    alpha_card.replaces_id = alpha_card.id
    beta_card = session.get(IdCard, created_b_id)
    assert beta_card is not None
    beta_card.replaces_id = beta_card.id
    beta_card.status = IdCardStatus.ACTIVE
    beta_card.handed_to = IdCardHandoverTo.SELF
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
    header_idx = next(i for i, r in enumerate(data_rows) if r and r[0] == "Card ID")
    assert data_rows[header_idx][:6] == [
        "Card ID",
        "Sevadar ID",
        "SIMSv1_Sevadar_ID",
        "First Name",
        "Last Name",
        "Centre",
    ]
    assert "Replaces Card ID" not in data_rows[header_idx]
    assert "Replaced By Card ID" not in data_rows[header_idx]
    assert "SIMSv1_Card_ID" not in data_rows[header_idx]
    assert "Card Code" not in data_rows[header_idx]
    rows = data_rows[header_idx + 1 :]
    assert len(rows) == 2
    by_name = {r[3]: r for r in rows}
    assert by_name["'=Asha"][0] == alpha.card_id
    assert by_name["'=Asha"][5] == centre.name
    assert by_name["'=Asha"][6] == "Not printed"
    assert by_name["Beta"][6] == "Given to sevadar"
    assert by_name["Beta"][9] == "The sevadar"
    assert by_name["'=Asha"][11] == "'+note"
    assert by_name["Beta"][0] == "3000425"
    assert by_name["Beta"][1] == "SVD-IDC-000002"
    assert by_name["Beta"][11] == "permanent card"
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
        make_sevadar_with_card(session, centre, first_name=centre.code, simsv1_sevadar_id=701 + i)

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
    header_idx = next(i for i, r in enumerate(data_rows) if r[0] == "Card ID")
    rows = data_rows[header_idx + 1 :]
    assert sorted(r[5] for r in rows) == sorted(c.name for c in centres)


def test_id_card_export_shows_local_issue_time_and_card_status_labels_in_filters(
    authz_client, session: Session
) -> None:
    centre = _make_centre(session, "LOC")
    user = _make_user(session, "exp06-local")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    _, card = make_sevadar_with_card(session, centre, first_name="Local", simsv1_sevadar_id=611)
    card.issued_at = datetime(2026, 3, 15, 9, 0, tzinfo=UTC)
    session.add(card)
    session.commit()

    resp = authz_client.get(API, params={"centre_id": centre.id, "status": ["DRAFT", "PRINTED"]})

    assert resp.status_code == 200, resp.text
    rows = list(csv.reader(io.StringIO(resp.text)))
    header_idx = next(i for i, r in enumerate(rows) if r and r[0] == "Card ID")
    data = dict(zip(rows[header_idx], rows[header_idx + 1], strict=True))
    assert data["Issued"] == "15 Mar 2026 08:00 pm"
    assert_no_iso_stamp_in_header_rows(rows)
    filters = next(r for r in rows if r and r[0] == "# Filters")
    assert "Status: Not printed, Printed" in filters[1]
