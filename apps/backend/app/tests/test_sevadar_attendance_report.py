"""Spec 10 RPT-01 — Sevadar Attendance Report (v1 column/filter parity)."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from datetime import date, datetime, time, timedelta

import pytest
from sqlmodel import Session, select

from app.models.attendance import AttendanceSource, SevadarAttendance
from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat, SangatAddress
from app.models.seva import Seva, SevaStatus
from app.models.seva_area import Event, EventType, SevaArea
from app.models.sevadar import EmergencyContact, Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.tests.export_assertions import assert_plain_words

API = "/api/v1/reports/attendance"
EXPORT = f"{API}/export"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _make_centre(session: Session, code: str = "ATT") -> Centre:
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
    last_name: str = "Sevadar",
    mobile: str = "0400111222",
    email: str = "sev@example.com",
    birth_year: int = 1990,
    status: SevadarStatus = SevadarStatus.ACTIVE,
) -> Sevadar:
    sangat = Sangat(
        centre_id=centre_id,
        first_name=first_name,
        last_name=last_name,
        mobile=mobile,
        gender=GenderEnum.FEMALE,
    )
    session.add(sangat)
    session.flush()
    session.add(
        SangatAddress(
            sangat_id=sangat.id,
            suburb="Carlton",
            postcode="3053",
            state="VIC",
            is_primary=True,
        )
    )
    sd = Sevadar(
        sangat_id=sangat.id,
        status=status,
        email=email,
        birth_year=birth_year,
    )
    session.add(sd)
    session.flush()
    session.add(
        EmergencyContact(
            sevadar_id=sd.id,
            name="Guardian",
            phone="0499888777",
            is_primary=True,
        )
    )
    session.commit()
    session.refresh(sd)
    return sd


def _att(
    session: Session,
    sevadar_id: str,
    day: date,
    *,
    centre_id: str,
    hour: int = 9,
    seva_area_id: str | None = None,
) -> SevadarAttendance:
    start = datetime.combine(day, time(hour))
    row = SevadarAttendance(
        sevadar_id=sevadar_id,
        centre_id=centre_id,
        start_time=start,
        event_time=start,
        business_day=day,
        end_time=start + timedelta(hours=2),
        event_end_time=start + timedelta(hours=2),
        source=AttendanceSource.MANUAL,
        seva_area_id=seva_area_id,
    )
    session.add(row)
    session.commit()
    return row


def test_report_columns_match_v1_parity(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session, "att-rpt-admin")
    _assign(session, user, centre.id)
    sd = _make_sevadar(session, centre.id, "Asha")
    sd.card_id = "VIC42"
    session.add(sd)
    session.commit()

    et = EventType(code="ET.ATT", name="Attendance Event Type")
    session.add(et)
    session.flush()
    cat = SevaArea(
        event_type_id=et.id,
        parent_centre_id=centre.id,
        name="Property",
        code="CAT.P",
        depth=0,
    )
    session.add(cat)
    session.flush()
    area = SevaArea(
        event_type_id=et.id,
        parent_centre_id=centre.id,
        parent_id=cat.id,
        name="Kitchen",
        code="AREA.K",
        depth=1,
    )
    session.add(area)
    session.flush()
    leaf = SevaArea(
        event_type_id=et.id,
        parent_centre_id=centre.id,
        parent_id=area.id,
        name="Dishwash",
        code="LEAF.D",
        depth=2,
    )
    session.add(leaf)
    session.flush()
    event = Event(centre_id=centre.id, event_type_id=et.id, name="Satsang", is_active=True)
    session.add(event)
    session.flush()
    session.add(
        Seva(
            sevadar_id=sd.id,
            event_id=event.id,
            seva_area_id=leaf.id,
            status=SevaStatus.ACTIVE,
        )
    )
    session.commit()

    d1 = date(2026, 3, 2)  # Monday
    d2 = date(2026, 3, 3)  # Tuesday
    _att(session, sd.id, d1, centre_id=centre.id, seva_area_id=leaf.id)
    # same day → count 1
    _att(session, sd.id, d1, centre_id=centre.id, hour=14, seva_area_id=leaf.id)
    _att(session, sd.id, d2, centre_id=centre.id, seva_area_id=leaf.id)

    authz_client.set_user(user)
    resp = authz_client.get(
        API,
        params={"centre_id": centre.id, "date_from": "2026-03-01", "date_to": "2026-03-31"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["summary"]["sevadar_count"] == 1
    assert body["summary"]["total_attendance_days"] == 2
    row = body["rows"][0]
    assert row["sevadar_name"] == "Asha Sevadar"
    assert row["phone"] == "0400111222"
    assert row["email"] == "sev@example.com"
    assert "Guardian" in row["emergency_contact"]
    assert "0499888777" in row["emergency_contact"]
    assert row["suburb"] == "Carlton"
    assert row["postcode"] == "3053"
    assert row["age"] == date.today().year - 1990
    assert row["gender"] == "FEMALE"
    assert row["attendance_count"] == 2
    assert row["status"] == "Active"
    assert row["card_id"] == "VIC42"

    export = authz_client.get(
        EXPORT,
        params={
            "centre_id": centre.id,
            "seva_area_id": leaf.id,
            "date_from": "2026-03-01",
            "date_to": "2026-03-31",
        },
    )
    assert export.status_code == 200, export.text
    filter_scope = json.loads(export.headers["X-Filter-Scope"])
    assert filter_scope["centres"] == [centre.name]
    assert filter_scope["seva_area"] == "Property / Kitchen / Dishwash"
    assert centre.id not in export.content.decode()
    assert sd.id not in export.content.decode()
    assert "# generation_id" not in export.content.decode()
    assert "X-Generation-Id" not in export.headers
    assert not re.search(
        r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
        export.content.decode(),
        re.IGNORECASE,
    )
    assert "Kitchen" in row["seva_areas"]
    assert "Dishwash" in row["seva_sub_areas"]


def test_weekday_and_weekend_filters(authz_client, session: Session) -> None:
    centre = _make_centre(session, "WD")
    user = _make_user(session, "att-wd")
    _assign(session, user, centre.id)
    sd = _make_sevadar(session, centre.id, "Week")
    # Mon 2026-03-02, Sat 2026-03-07
    _att(session, sd.id, date(2026, 3, 2), centre_id=centre.id)
    _att(session, sd.id, date(2026, 3, 7), centre_id=centre.id)

    authz_client.set_user(user)
    mon = authz_client.get(
        API,
        params={
            "centre_id": centre.id,
            "date_from": "2026-03-01",
            "date_to": "2026-03-31",
            "weekday": 1,  # Monday (ISO)
        },
    )
    assert mon.status_code == 200
    assert mon.json()["rows"][0]["attendance_count"] == 1

    weekend = authz_client.get(
        API,
        params={
            "centre_id": centre.id,
            "date_from": "2026-03-01",
            "date_to": "2026-03-31",
            "weekend": True,
        },
    )
    assert weekend.status_code == 200
    assert weekend.json()["rows"][0]["attendance_count"] == 1


def test_year_quarter_filters(authz_client, session: Session) -> None:
    centre = _make_centre(session, "YQ")
    user = _make_user(session, "att-yq")
    _assign(session, user, centre.id)
    sd = _make_sevadar(session, centre.id, "Year")
    _att(session, sd.id, date(2026, 2, 10), centre_id=centre.id)  # Q1
    _att(session, sd.id, date(2026, 5, 10), centre_id=centre.id)  # Q2

    authz_client.set_user(user)
    q1 = authz_client.get(API, params={"centre_id": centre.id, "year": 2026, "quarter": 1})
    assert q1.status_code == 200
    assert q1.json()["rows"][0]["attendance_count"] == 1


def test_export_csv_columns_checksum_and_formula_safety(authz_client, session: Session) -> None:
    centre = _make_centre(session, "EX")
    user = _make_user(session, "att-ex")
    _assign(session, user, centre.id)
    sd = _make_sevadar(
        session,
        centre.id,
        "=Asha",
        last_name="Test",
        email="+evil@example.com",
    )
    _att(session, sd.id, date(2026, 4, 1), centre_id=centre.id)

    authz_client.set_user(user)
    resp = authz_client.get(
        EXPORT,
        params={"centre_id": centre.id, "date_from": "2026-04-01", "date_to": "2026-04-30"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.content
    assert resp.headers["X-Checksum-SHA256"] == hashlib.sha256(body).hexdigest()
    assert resp.headers["X-Classification"] == "TRANSIENT"
    text = body.decode("utf-8")
    assert "'=Asha" in text or "Asha" in text
    reader = csv.reader(io.StringIO(text))
    assert_plain_words(list(csv.reader(io.StringIO(text))), heading_first_cell="Sevadar name")
    rows = [r for r in reader if r and not r[0].startswith("#")]
    assert rows[0] == [
        "Sevadar name",
        "Phone",
        "Email",
        "Emergency contact",
        "Suburb",
        "Post code",
        "Age",
        "Gender",
        "Attendance count",
        "Status",
        "SIMS v1 Sevadar ID",
        "Card ID",
        "Seva areas",
        "Seva sub areas",
    ]
    data = rows[1]
    assert data[0].startswith("'") or not data[0].startswith("=")
    assert data[8] == "1"

    audits = session.exec(
        select(AuditLog).where(
            AuditLog.action == "reports.attendance.export",
            AuditLog.created_by == user.id,
        )
    ).all()
    assert len(audits) == 1


def test_export_denied_without_export_perm(authz_client, session: Session) -> None:
    centre = _make_centre(session, "DN")
    admin = _make_user(session, "att-dn-admin")
    _assign(session, admin, centre.id)
    sd = _make_sevadar(session, centre.id, "Denied")
    _att(session, sd.id, date(2026, 4, 1), centre_id=centre.id)

    coord = _make_user(session, "att-dn-coord")
    _assign(session, coord, centre.id, Role.COORDINATOR)

    authz_client.set_user(coord)
    assert authz_client.get(API).status_code == 200
    denied = authz_client.get(EXPORT, params={"centre_id": centre.id})
    assert denied.status_code == 403
    assert "Content-Disposition" not in denied.headers
    audits = session.exec(
        select(AuditLog).where(AuditLog.action == "reports.attendance.export.denied")
    ).all()
    assert len(audits) >= 1


def test_attendance_export_applies_search_filter(authz_client, session: Session) -> None:
    centre = _make_centre(session, "SEARCH")
    user = _make_user(session, "att-search")
    _assign(session, user, centre.id)
    match = _make_sevadar(session, centre.id, "Kuljit")
    other = _make_sevadar(session, centre.id, "Other")
    _att(session, match.id, date(2026, 4, 1), centre_id=centre.id)
    _att(session, other.id, date(2026, 4, 1), centre_id=centre.id)

    authz_client.set_user(user)
    response = authz_client.get(
        EXPORT,
        params={"centre_id": centre.id, "search": "Kuljit"},
    )

    assert response.status_code == 200, response.text
    rows = list(csv.reader(io.StringIO(response.content.decode("utf-8"))))
    data_rows = [row for row in rows if row and not row[0].startswith("#")][1:]
    assert len(data_rows) == 1
    assert "Kuljit" in data_rows[0][0]


def test_weekday_filter_accepts_several_days(authz_client, session: Session) -> None:
    centre = _make_centre(session, "MWD")
    user = _make_user(session, "att-mwd")
    _assign(session, user, centre.id)
    sd = _make_sevadar(session, centre.id, "Multi")
    # Mon 2026-03-02, Wed 2026-03-04, Sat 2026-03-07
    for day in (date(2026, 3, 2), date(2026, 3, 4), date(2026, 3, 7)):
        _att(session, sd.id, day, centre_id=centre.id)

    authz_client.set_user(user)
    resp = authz_client.get(
        API,
        params=[("centre_id", centre.id), ("weekday", 1), ("weekday", 6)],
    )

    assert resp.status_code == 200, resp.text
    assert resp.json()["rows"][0]["attendance_count"] == 2
    assert resp.json()["summary"]["weekday"] == [1, 6]


def test_quarter_filter_accepts_several_quarters_without_a_year(
    authz_client, session: Session
) -> None:
    centre = _make_centre(session, "MQ")
    user = _make_user(session, "att-mq")
    _assign(session, user, centre.id)
    sd = _make_sevadar(session, centre.id, "Quarters")
    _att(session, sd.id, date(2025, 2, 10), centre_id=centre.id)  # Q1
    _att(session, sd.id, date(2026, 5, 10), centre_id=centre.id)  # Q2
    _att(session, sd.id, date(2026, 8, 10), centre_id=centre.id)  # Q3
    _att(session, sd.id, date(2026, 11, 10), centre_id=centre.id)  # Q4

    authz_client.set_user(user)
    every_year = authz_client.get(
        API, params=[("centre_id", centre.id), ("quarter", 1), ("quarter", 4)]
    )
    assert every_year.status_code == 200, every_year.text
    assert every_year.json()["rows"][0]["attendance_count"] == 2

    one_year = authz_client.get(
        API,
        params=[("centre_id", centre.id), ("year", 2026), ("quarter", 1), ("quarter", 4)],
    )
    assert one_year.status_code == 200, one_year.text
    assert one_year.json()["rows"][0]["attendance_count"] == 1

    rejected = authz_client.get(API, params={"centre_id": centre.id, "quarter": 5})
    assert rejected.status_code == 422


def _category_tree(session: Session, centre: Centre, code: str, category: str) -> SevaArea:
    """Event type -> category -> area -> leaf; returns the leaf."""
    event_type = EventType(code=f"ET.{code}", name=f"{code} event type")
    session.add(event_type)
    session.flush()
    parent_id = None
    node: SevaArea | None = None
    for depth, name in enumerate((category, "Area", "Leaf")):
        node = SevaArea(
            event_type_id=event_type.id,
            parent_centre_id=centre.id,
            parent_id=parent_id,
            name=name,
            code=f"{code}.{depth}",
            depth=depth,
        )
        session.add(node)
        session.flush()
        parent_id = node.id
    session.commit()
    assert node is not None
    return node


def _active_seva(session: Session, sevadar: Sevadar, leaf: SevaArea, centre: Centre) -> None:
    event = Event(
        centre_id=centre.id,
        event_type_id=leaf.event_type_id,
        name=f"Event {leaf.code}",
        is_active=True,
    )
    session.add(event)
    session.flush()
    session.add(
        Seva(
            sevadar_id=sevadar.id,
            event_id=event.id,
            seva_area_id=leaf.id,
            status=SevaStatus.ACTIVE,
        )
    )
    session.commit()


def test_event_type_and_category_filters_match_active_seva(authz_client, session: Session) -> None:
    centre = _make_centre(session, "EVC")
    user = _make_user(session, "att-evc")
    _assign(session, user, centre.id)
    satsang_leaf = _category_tree(session, centre, "SAT", "Property")
    bhandara_leaf = _category_tree(session, centre, "BHA", "Kitchen")
    in_satsang = _make_sevadar(session, centre.id, "Satsang")
    in_bhandara = _make_sevadar(session, centre.id, "Bhandara")
    _active_seva(session, in_satsang, satsang_leaf, centre)
    _active_seva(session, in_bhandara, bhandara_leaf, centre)
    # Migrated attendance carries no seva area, so matching uses the active seva.
    _att(session, in_satsang.id, date(2026, 4, 1), centre_id=centre.id)
    _att(session, in_bhandara.id, date(2026, 4, 1), centre_id=centre.id)

    authz_client.set_user(user)
    by_event = authz_client.get(
        API, params={"centre_id": centre.id, "event_type_id": satsang_leaf.event_type_id}
    )
    assert by_event.status_code == 200, by_event.text
    assert [r["sevadar_name"] for r in by_event.json()["rows"]] == ["Satsang Sevadar"]

    by_category = authz_client.get(API, params={"centre_id": centre.id, "category": "Kitchen"})
    assert by_category.status_code == 200, by_category.text
    assert [r["sevadar_name"] for r in by_category.json()["rows"]] == ["Bhandara Sevadar"]

    by_area = authz_client.get(
        API, params={"centre_id": centre.id, "seva_area_id": satsang_leaf.id}
    )
    assert by_area.status_code == 200, by_area.text
    assert [r["sevadar_name"] for r in by_area.json()["rows"]] == ["Satsang Sevadar"]

    export = authz_client.get(
        EXPORT,
        params=[
            ("centre_id", centre.id),
            ("event_type_id", satsang_leaf.event_type_id),
            ("category", "Property"),
            ("quarter", 2),
            ("weekday", 3),
        ],
    )
    assert export.status_code == 200, export.text
    filters = next(
        row for row in csv.reader(io.StringIO(export.content.decode())) if row[0] == "# Filters"
    )[1]
    assert "Event type: SAT event type" in filters
    assert "Category: Property" in filters
    assert "Quarter: Q2" in filters
    assert "Weekday: Wednesday" in filters
