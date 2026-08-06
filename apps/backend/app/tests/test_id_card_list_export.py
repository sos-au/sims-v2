"""Spec 10 EXP-06 — ID-card register changelist CSV export."""

from __future__ import annotations

import csv
import hashlib
import io
from datetime import date, timedelta

import pytest
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar, SevdarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole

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


def _assign(session: Session, user: User, centre_id: str, role: Role = Role.CENTRE_ADMIN) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def _make_sevadar(
    session: Session,
    centre_id: str,
    first_name: str,
    *,
    legacy_id: int | None = None,
) -> Sevadar:
    sangat = Sangat(
        centre_id=centre_id,
        first_name=first_name,
        last_name="Holder",
    )
    session.add(sangat)
    session.flush()
    sd = Sevadar(
        sangat_id=sangat.id,
        status=SevdarStatus.ACTIVE,
        legacy_sevadar_id=legacy_id,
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

    alpha = _make_sevadar(session, centre.id, "=Asha", legacy_id=601)
    beta = _make_sevadar(session, centre.id, "Beta", legacy_id=602)
    other_sd = _make_sevadar(session, other.id, "Other", legacy_id=603)

    expires = (date.today() + timedelta(days=30)).isoformat()
    past = (date.today() - timedelta(days=1)).isoformat()

    created_a = authz_client.post(
        "/api/v1/id-cards",
        json={
            "sevadar_id": alpha.id,
            "expires_at": expires,
            "initial_status": "READY",
            "comments": "+note",
        },
    )
    assert created_a.status_code == 201, created_a.text

    created_b = authz_client.post(
        "/api/v1/id-cards",
        json={
            "sevadar_id": beta.id,
            "expires_at": past,
            "initial_status": "DRAFT",
            "comments": "expired draft",
        },
    )
    assert created_b.status_code == 201, created_b.text

    # Issue other-centre card as a second admin so isolation is real.
    other_admin = _make_user(session, "exp06-other")
    _assign(session, other_admin, other.id)
    authz_client.set_user(other_admin)
    created_o = authz_client.post(
        "/api/v1/id-cards",
        json={"sevadar_id": other_sd.id, "initial_status": "DRAFT"},
    )
    assert created_o.status_code == 201, created_o.text

    authz_client.set_user(user)
    resp = authz_client.get(API, params={"centre_id": centre.id})
    assert resp.status_code == 200, resp.text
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
        "Card Code",
        "Sevadar ID",
        "Legacy ID",
        "First Name",
        "Last Name",
    ]
    rows = data_rows[header_idx + 1 :]
    assert len(rows) == 2
    by_name = {r[4]: r for r in rows}
    assert by_name["'=Asha"][1] == "IDC-601"
    assert by_name["'=Asha"][6] == centre.name
    assert by_name["'=Asha"][7] == "READY"
    assert by_name["'=Asha"][16] == "'+note"
    assert by_name["Beta"][10] == "true"
    assert other_sd.id not in {r[2] for r in rows}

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
