"""Plan 25 Package 3 — allocation report CSV export provenance (Decision 029/013)."""

from __future__ import annotations

import csv
import hashlib
import io
import json

import pytest
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.role_enum import Role
from app.models.seva import SevaStatus
from app.models.seva_area import SevaArea
from app.services.allocation_report_export import csv_neutralise
from app.tests.export_assertions import assert_no_uuid_in_download, assert_plain_words
from app.tests.test_allocation_report import (
    _add_demand,
    _add_seva,
    _assign,
    _make_sevadar,
    _make_user,
    _world,
)

API = "/api/v1/reports/allocation"
EXPORT = f"{API}/export"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def test_csv_neutralise_formula_prefix() -> None:
    assert csv_neutralise("=1+1") == "'=1+1"
    assert csv_neutralise("+cmd") == "'+cmd"
    assert csv_neutralise("-1") == "'-1"
    assert csv_neutralise("@SUM(A1)") == "'@SUM(A1)"
    assert csv_neutralise("  =hid") == "'  =hid"
    assert csv_neutralise("Kitchen") == "Kitchen"
    assert csv_neutralise(None) == ""


def test_export_denied_without_export_perm_audits_no_artefact(
    authz_client, session: Session
) -> None:
    centre, _et, _cat, _area, leaf, event, admin = _world(session, "DN")
    _add_demand(
        session, event_id=event.id, seva_area_id=leaf.id, required_count=2, actor_id=admin.id
    )
    coord = _make_user(session, "coord-dn@sims.org.au")
    _assign(session, coord, Role.COORDINATOR, centre_id=centre.id)

    authz_client.set_user(coord)
    assert authz_client.get(API).status_code == 200
    denied = authz_client.get(EXPORT)
    assert denied.status_code == 403
    assert "Content-Disposition" not in denied.headers
    assert "X-Checksum-SHA256" not in denied.headers
    assert b"reports.allocation.export" in denied.content

    audits = session.exec(
        select(AuditLog).where(
            AuditLog.entity_type == "allocation_report_export",
            AuditLog.action == "reports.allocation.export.denied",
            AuditLog.created_by == coord.id,
        )
    ).all()
    assert len(audits) == 1
    assert audits[0].new_value == "reports.allocation.export"

    unknown_centre = authz_client.get(EXPORT, params={"centre_id": "missing-centre"})
    assert unknown_centre.status_code == 403


def test_export_formula_neutralised(authz_client, session: Session) -> None:
    centre, et, _cat, area, _leaf, event, user = _world(session, "FM")
    # Rename event / add formula-named leaf after world create
    event.name = "=1+1"
    session.add(event)
    leaf = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=et.id,
        parent_id=area.id,
        name="@CMD|drop",
        code="LEAF.FMX",
        depth=2,
    )
    session.add(leaf)
    session.commit()
    session.refresh(leaf)
    _add_demand(
        session, event_id=event.id, seva_area_id=leaf.id, required_count=1, actor_id=user.id
    )

    authz_client.set_user(user)
    resp = authz_client.get(EXPORT, params={"event_id": event.id, "sub_area_id": leaf.id})
    assert resp.status_code == 200, resp.text
    text = resp.content.decode("utf-8")
    assert "'=1+1" in text
    assert "'@CMD|drop" in text
    # Raw formula cells must not appear unquoted as a CSV field start
    reader = csv.reader(io.StringIO(text))
    all_rows = list(csv.reader(io.StringIO(text)))
    assert_plain_words(all_rows, heading_first_cell="Event")
    data_rows = [r for r in reader if r and not r[0].startswith("#") and r[0] != "Event"]
    for row in data_rows:
        if len(row) < 5:
            continue
        assert not row[0].startswith("=")
        assert not row[4].startswith("@")


def test_export_checksum_and_frozen_filters(authz_client, session: Session) -> None:
    _centre, _et, category, area, leaf, event, user = _world(session, "CK")
    _add_demand(
        session, event_id=event.id, seva_area_id=leaf.id, required_count=3, actor_id=user.id
    )
    authz_client.set_user(user)
    params = {
        "event_id": event.id,
        "category_id": category.id,
        "area_id": area.id,
        "sub_area_id": leaf.id,
        "centre_id": _centre.id,
    }
    resp = authz_client.get(EXPORT, params=params)
    assert resp.status_code == 200
    body = resp.content
    assert_no_uuid_in_download(resp)
    assert resp.headers["X-Checksum-SHA256"] == hashlib.sha256(body).hexdigest()
    assert resp.headers["X-Classification"] == "TRANSIENT"
    assert "X-Generated-At" in resp.headers
    assert "X-Generation-Id" not in resp.headers
    assert "X-Stream-Expires-At" in resp.headers
    scope = json.loads(resp.headers["X-Filter-Scope"])
    assert scope == {
        "centres": [_centre.name],
        "event": event.name,
        "category": category.name,
        "area": f"{category.name} / {area.name}",
        "sub_area": f"{category.name} / {area.name} / {leaf.name}",
        "limit": 1000,
    }
    text = body.decode("utf-8")
    for label in (event.name, _centre.name, category.name, area.name, leaf.name):
        assert label in text
    for identifier in (event.id, _centre.id, category.id, area.id, leaf.id):
        assert identifier not in text


def test_export_total_matches_summary(authz_client, session: Session) -> None:
    centre, _et, _cat, area, leaf, event, user = _world(session, "TT")
    leaf2 = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event.event_type_id,
        parent_id=area.id,
        name="Leaf TT2",
        code="LEAF.TT2",
        depth=2,
    )
    session.add(leaf2)
    session.commit()
    session.refresh(leaf2)
    _add_demand(
        session, event_id=event.id, seva_area_id=leaf.id, required_count=2, actor_id=user.id
    )
    _add_demand(
        session, event_id=event.id, seva_area_id=leaf2.id, required_count=1, actor_id=user.id
    )
    s1 = _make_sevadar(session, centre.id, "A")
    s2 = _make_sevadar(session, centre.id, "B")
    _add_seva(session, sevadar_id=s1.id, event_id=event.id, seva_area_id=leaf.id)
    _add_seva(session, sevadar_id=s2.id, event_id=event.id, seva_area_id=leaf.id)
    _add_seva(session, sevadar_id=s1.id, event_id=event.id, seva_area_id=leaf2.id)
    _add_seva(
        session,
        sevadar_id=s2.id,
        event_id=event.id,
        seva_area_id=leaf2.id,
        status=SevaStatus.INACTIVE,
    )

    authz_client.set_user(user)
    report = authz_client.get(API, params={"event_id": event.id}).json()
    export = authz_client.get(EXPORT, params={"event_id": event.id})
    assert export.status_code == 200
    rows = list(csv.reader(io.StringIO(export.content.decode("utf-8"))))
    total = next(r for r in rows if len(r) > 1 and r[1] == "Total")
    # Columns: Event, Centre, Category, Area, Sub-area, Required,
    # Allocated, Variance, Status, Allocation source
    assert int(total[5]) == report["summary"]["required_count"]
    assert int(total[6]) == report["summary"]["allocated"]
    assert int(total[7]) == report["summary"]["variance"]
    assert total[8] == report["summary"]["status"]
    header = next(r for r in rows if r and r[0] == "Event")
    assert header == [
        "Event",
        "Centre",
        "Category",
        "Area",
        "Sub-area",
        "Required",
        "Allocated",
        "Variance",
        "Status",
        "Allocation source",
    ]
    assert total[9] == ""


def test_export_success_audit_correlates_checksum(authz_client, session: Session) -> None:
    _centre, _et, _cat, _area, leaf, event, user = _world(session, "AU")
    _add_demand(
        session, event_id=event.id, seva_area_id=leaf.id, required_count=1, actor_id=user.id
    )
    authz_client.set_user(user)
    resp = authz_client.get(EXPORT)
    assert resp.status_code == 200
    assert_no_uuid_in_download(resp)
    checksum = resp.headers["X-Checksum-SHA256"]
    audits = session.exec(
        select(AuditLog).where(
            AuditLog.entity_type == "allocation_report_export",
            AuditLog.created_by == user.id,
            AuditLog.action == "reports.allocation.export",
        )
    ).all()
    assert len(audits) == 1
    assert audits[0].entity_id
    assert audits[0].new_value == checksum
    assert audits[0].created_by == user.id
    scope = json.loads(audits[0].old_value or "{}")
    assert scope["event"] is None
