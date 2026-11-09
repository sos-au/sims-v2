"""Induction Compliance Report (Spec 10) — split from the combined compliance report."""

from __future__ import annotations

import csv
import hashlib
import io
import json
from datetime import date, timedelta

import pytest
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import CertificateType, Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.tests.export_assertions import assert_no_uuid_in_download, assert_plain_words

API = "/api/v1/reports/induction"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _make_centre(session: Session, code: str = "IND") -> Centre:
    centre = Centre(name=f"Centre {code}", code=code, state="VIC")
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _make_user(session: Session, username: str = "induction-admin") -> User:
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
    induction_completed: bool = False,
    induction_completed_at: date | None = None,
    mobile: str | None = None,
    card_id: str | None = None,
) -> Sevadar:
    sangat = Sangat(
        centre_id=centre_id,
        first_name=first_name,
        last_name="Test",
        gender=GenderEnum.FEMALE,
        mobile=mobile,
    )
    session.add(sangat)
    session.flush()
    sd = Sevadar(
        sangat_id=sangat.id,
        status=SevadarStatus.ACTIVE,
        induction_completed=induction_completed,
        induction_completed_at=induction_completed_at,
        card_id=card_id,
    )
    session.add(sd)
    session.commit()
    session.refresh(sd)
    return sd


def test_induction_report_rows_and_summary(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    today = date.today()
    _make_sevadar(session, centre.id, "Incomplete", mobile="0400333444")
    _make_sevadar(
        session,
        centre.id,
        "Complete",
        induction_completed=True,
        induction_completed_at=today - timedelta(days=10),
    )
    _make_sevadar(session, centre.id, "NoDate", induction_completed=True)

    response = authz_client.get(API, params={"centre_id": centre.id})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["summary"]["incomplete"] == 1
    assert body["summary"]["complete"] == 1
    assert body["summary"]["complete_no_date"] == 1
    by_name = {r["first_name"]: r["status"] for r in body["rows"]}
    assert by_name["Incomplete"] == "INCOMPLETE"
    assert by_name["Complete"] == "COMPLETE"
    assert by_name["NoDate"] == "COMPLETE_NO_DATE"
    assert (
        next(row for row in body["rows"] if row["first_name"] == "Incomplete")["phone"]
        == "0400333444"
    )


def test_induction_report_filters_by_status(authz_client, session: Session) -> None:
    centre = _make_centre(session, "IND2")
    user = _make_user(session, "induction-filter")
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    _make_sevadar(session, centre.id, "AIncomplete")
    _make_sevadar(
        session,
        centre.id,
        "ZComplete",
        induction_completed=True,
        induction_completed_at=date.today(),
    )

    response = authz_client.get(
        API, params={"centre_id": centre.id, "induction_status": "INCOMPLETE"}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert [r["first_name"] for r in body["rows"]] == ["AIncomplete"]
    assert body["summary"]["row_count"] == 1


def test_induction_report_requires_permission(authz_client, session: Session) -> None:
    centre = _make_centre(session, "IND3")
    user = _make_user(session, "induction-viewer-only")
    _assign(session, user, centre.id, Role.VIEWER)
    authz_client.set_user(user)

    # VIEWER has reports.induction.read via READ_PERMISSIONS
    ok = authz_client.get(API, params={"centre_id": centre.id})
    assert ok.status_code == 200, ok.text

    denied = authz_client.get(f"{API}/export", params={"centre_id": centre.id})
    assert denied.status_code in {401, 403}


def test_induction_export_has_provenance(authz_client, session: Session) -> None:
    centre = _make_centre(session, "IND4")
    user = _make_user(session, "induction-export")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    _make_sevadar(session, centre.id, "=Formula")

    response = authz_client.get(
        f"{API}/export",
        params={"centre_id": centre.id, "as_of": "2026-01-15", "limit": 1},
    )
    assert response.status_code == 200, response.text
    assert response.headers["X-Checksum-SHA256"] == hashlib.sha256(response.content).hexdigest()
    scope = json.loads(response.headers["X-Filter-Scope"])
    assert scope["as_of"] == "2026-01-15"
    assert scope["centres"] == [centre.name]
    assert "'=Formula" in response.content.decode("utf-8")


def test_induction_export_uses_public_labels(authz_client, session: Session) -> None:
    centre = _make_centre(session, "PUBLIC")
    centre.name = "Melbourne Regional Centre"
    user = _make_user(session, "induction-public-export")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    _make_sevadar(session, centre.id, "Exported")
    certificate_type = CertificateType(
        centre_id=centre.id,
        name="Working With Children Check",
        code="WWCC",
    )
    session.add(certificate_type)
    session.commit()

    response = authz_client.get(
        f"{API}/export",
        params={"centre_id": centre.id},
    )

    assert response.status_code == 200, response.text
    assert_no_uuid_in_download(response)
    rows = list(csv.reader(io.StringIO(response.text)))
    assert rows[0][3] == "Centre"
    assert_plain_words(rows, classification=None, heading_first_cell="Sevadar")
    assert "Melbourne Regional Centre" in response.text
    assert centre.id not in response.text
    assert certificate_type.id not in response.text
    scope = json.loads(response.headers["X-Filter-Scope"])
    assert scope["centres"] == ["Melbourne Regional Centre"]
    assert scope["selected_centre"] == "Melbourne Regional Centre"
    assert not any(key.endswith("_id") for key in scope)


def test_induction_report_shows_new_card_id(authz_client, session: Session) -> None:
    centre = _make_centre(session, "IND5")
    user = _make_user(session, "induction-card-id")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    _make_sevadar(session, centre.id, "Newcomer", card_id="3000425")

    body = authz_client.get(API, params={"centre_id": centre.id}).json()
    assert body["rows"][0]["card_id"] == "3000425"
    assert "simsv1_card_id" not in body["rows"][0]

    export = authz_client.get(f"{API}/export", params={"centre_id": centre.id})
    rows = [r for r in csv.reader(io.StringIO(export.text)) if r and not r[0].startswith("#")]
    assert "Card ID" in rows[0]
    assert rows[1][rows[0].index("Card ID")] == "3000425"


def test_report_without_a_centre_uses_the_database_centre_day(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import induction_report

    monkeypatch.setattr(induction_report, "database_today", lambda db: date(2031, 1, 1))

    report = induction_report.build_induction_report(session, allowed_centres=None)

    assert report.summary.as_of == date(2031, 1, 1)
