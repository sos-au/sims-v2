"""Spec 10 RPT-08 — Attendance register row CSV export."""

from __future__ import annotations

import csv
import hashlib
import io
from datetime import date, datetime

import pytest
from sqlmodel import Session, select

from app.models.attendance import AttendanceSource, SevadarAttendance
from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole

API = "/api/v1/attendance/register/export"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _make_centre(session: Session, code: str = "ARX") -> Centre:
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
    simsv1_sevadar_id: int | None = None,
    card_id: str | None = None,
) -> Sevadar:
    sangat = Sangat(
        centre_id=centre_id, first_name=first_name, last_name="Attendee", gender=GenderEnum.FEMALE
    )
    session.add(sangat)
    session.flush()
    sd = Sevadar(
        sangat_id=sangat.id,
        status=SevadarStatus.ACTIVE,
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
    user = _make_user(session, "rpt08-admin")
    _assign(session, user, centre.id)

    alpha = _make_sevadar(session, centre.id, "=Asha", simsv1_sevadar_id=701)
    beta = _make_sevadar(session, centre.id, "Beta", simsv1_sevadar_id=702, card_id="3000425")
    other_sd = _make_sevadar(session, other.id, "Other", simsv1_sevadar_id=703)

    day = date(2026, 3, 15)
    start = datetime(2026, 3, 15, 9, 0, 0)
    end = datetime(2026, 3, 15, 12, 0, 0)
    session.add(
        SevadarAttendance(
            sevadar_id=alpha.id,
            centre_id=centre.id,
            business_day=day,
            event_time=start,
            event_end_time=end,
            start_time=start,
            end_time=end,
            source=AttendanceSource.MANUAL,
            manual_reason="+late",
        )
    )
    session.add(
        SevadarAttendance(
            sevadar_id=beta.id,
            centre_id=centre.id,
            business_day=day,
            event_time=start,
            start_time=start,
            source=AttendanceSource.QR,
        )
    )
    session.add(
        SevadarAttendance(
            sevadar_id=other_sd.id,
            centre_id=other.id,
            business_day=day,
            event_time=start,
            start_time=start,
            source=AttendanceSource.MANUAL,
        )
    )
    session.commit()

    authz_client.set_user(user)
    resp = authz_client.get(
        API,
        params={"centre_id": centre.id, "from": "2026-03-01", "to": "2026-03-31"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.content
    assert resp.headers["X-Checksum-SHA256"] == hashlib.sha256(body).hexdigest()
    assert resp.headers["X-Classification"] == "TRANSIENT"
    assert "attendance_register_" in resp.headers.get("Content-Disposition", "")

    text = body.decode("utf-8")
    reader = csv.reader(io.StringIO(text))
    all_rows = list(reader)
    assert all_rows[0][0].startswith("# SIMS")
    data_rows = [r for r in all_rows if r and not str(r[0]).startswith("# ")]
    header_idx = next(i for i, r in enumerate(data_rows) if r and r[0] == "Sevadar ID")
    csv_headers = data_rows[header_idx]
    assert "Attendance ID" not in csv_headers
    assert "Centre ID" not in csv_headers
    assert "Centre" in csv_headers
    assert csv_headers[:7] == [
        "Sevadar ID",
        "SIMSv1_Sevadar_ID",
        "Card ID",
        "First Name",
        "Last Name",
        "Centre",
        "Seva Area",
    ]
    rows = data_rows[header_idx + 1 :]
    assert len(rows) == 2
    by_name = {r[3]: r for r in rows}
    assert by_name["'=Asha"][5] == centre.name
    assert by_name["'=Asha"][10] == "CLOSED"
    assert by_name["'=Asha"][11] == "180"
    assert by_name["'=Asha"][15] == "'+late"
    assert by_name["Beta"][10] == "OPEN"
    assert by_name["Beta"][2] == "3000425"
    assert other_sd.id not in text
    assert alpha.id not in text
    assert beta.id not in text

    audits = session.exec(
        select(AuditLog).where(AuditLog.action == "attendance.register.export")
    ).all()
    assert len(audits) == 1
    assert audits[0].new_value is not None
    assert "'rows': 2" in audits[0].new_value


def test_dashboard_export_never_exposes_internal_ids(authz_client, session: Session) -> None:
    centre = _make_centre(session, "DASH")
    user = _make_user(session, "dash-export")
    _assign(session, user, centre.id)
    sd = _make_sevadar(session, centre.id, "Dashboard", simsv1_sevadar_id=704)
    session.add(
        SevadarAttendance(
            sevadar_id=sd.id,
            centre_id=centre.id,
            business_day=date(2026, 3, 15),
            event_time=datetime(2026, 3, 15, 9, 0),
            start_time=datetime(2026, 3, 15, 9, 0),
            source=AttendanceSource.MANUAL,
        )
    )
    session.commit()

    authz_client.set_user(user)
    response = authz_client.get("/api/v1/attendance/dashboard/export")

    assert response.status_code == 200, response.text
    assert centre.id not in response.text
    assert sd.id not in response.text
    assert centre.id not in str(response.headers)
    assert sd.id not in str(response.headers)


def test_export_denied_without_permission(authz_client, session: Session) -> None:
    centre = _make_centre(session, "DEN")
    user = _make_user(session, "rpt08-viewer")
    _assign(session, user, centre.id, role=Role.VIEWER)

    authz_client.set_user(user)
    resp = authz_client.get(API, params={"centre_id": centre.id})
    assert resp.status_code == 403
    denied = session.exec(
        select(AuditLog).where(AuditLog.action == "attendance.register.export.denied")
    ).all()
    assert len(denied) >= 1
