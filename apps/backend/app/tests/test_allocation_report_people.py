"""Allocation detail never grants a wider audience than its count and home profiles."""

import pytest
from sqlmodel import select

from app.core.config import settings
from app.core.time import utc_now
from app.models.base import new_uuid
from app.models.role_enum import Role, permission_id, role_id
from app.models.seva import SevaStatus
from app.models.seva_area import Event
from app.models.tour_eoi import TourEoiSubmission
from app.models.user import RolePermission
from app.tests.test_allocation_report import (
    _add_demand,
    _add_seva,
    _make_sevadar,
    _world,
)
from app.tests.test_tour_allocation import _input, data  # noqa: F401 (fixture)

API = "/api/v1/reports/allocation"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def test_exact_operational_people_and_restricted_scope(authz_client, session):
    centre, _, _, _, area, event, viewer = _world(session, "PE")
    other, _, _, _, elsewhere, other_event, outsider = _world(session, "PX")
    elsewhere.name = area.name
    session.add(elsewhere)
    session.commit()
    want = _add_demand(
        session, event_id=event.id, seva_area_id=area.id, required_count=4, actor_id=viewer.id
    )
    other_demand = _add_demand(
        session,
        event_id=other_event.id,
        seva_area_id=elsewhere.id,
        required_count=4,
        actor_id=outsider.id,
    )
    visible = _make_sevadar(session, centre.id, "Visible")
    hidden = _make_sevadar(session, other.id, "Private")
    elsewhere_person = _make_sevadar(session, centre.id, "Elsewhere")
    common = {"event_id": event.id, "seva_area_id": area.id}
    for sid in (visible.id, visible.id, hidden.id):
        _add_seva(session, sevadar_id=sid, **common)
    _add_seva(session, sevadar_id=elsewhere_person.id, **common, status=SevaStatus.CLOSED)
    _add_seva(session, sevadar_id=elsewhere_person.id, **common, deleted_at=utc_now())
    _add_seva(session, sevadar_id=elsewhere_person.id, event_id=event.id, seva_area_id=elsewhere.id)
    _add_seva(
        session, sevadar_id=elsewhere_person.id, event_id=other_event.id, seva_area_id=area.id
    )
    authz_client.set_user(viewer)
    report = authz_client.get(API).json()["rows"]
    assert len(report) == 1 and report[0]["allocated"] == 2 and report[0]["can_view_people"]
    url = f"{API}/demands/{want.id}/people"
    result = authz_client.get(url)
    assert result.status_code == 200, result.text
    assert result.headers["cache-control"] == "private, no-store"
    assert result.json() == {
        "allocation_source": "operational_seva",
        "restricted_count": 1,
        "people": [{"display_name": "Visible Kaur", "centre_name": centre.name, "role": "SEVADAR"}],
    }
    assert authz_client.get(f"{API}/demands/{other_demand.id}/people").status_code == 404
    assert authz_client.post(url, json={}).status_code == 405
    perm = session.exec(
        select(RolePermission).where(
            RolePermission.role_id == role_id(Role.CENTRE_ADMIN),
            RolePermission.permission_id == permission_id("sevadar.read"),
        )
    ).one()
    session.delete(perm)
    session.commit()
    assert authz_client.get(API).json()["rows"][0]["can_view_people"] is False
    assert authz_client.get(url).status_code == 403
    want.deleted_at = utc_now()
    session.add(want)
    session.commit()
    assert authz_client.get(url).status_code == 404


def test_remove_from_review_only_changes_the_selected_area(authz_client, data):  # noqa: F811
    for target in (data.a, data.b):
        assert authz_client.post(data.url, json=_input(data.mel_eoi, target)).status_code == 204
    url = f"{API}/demands/{data.a}/people"
    record = authz_client.get(url).json()["people"][0]["removal"]
    selected = [{"id": record["assignment_id"], "version": record["version"]}]
    action = data.url + "/bulk-remove"
    assert (
        authz_client.post(action, json={"target_id": data.b, "assignments": selected}).status_code
        == 409
    )
    assert (
        authz_client.post(action, json={"target_id": data.a, "assignments": selected}).status_code
        == 204
    )
    assert authz_client.get(url).json()["people"] == []
    assert len(authz_client.get(f"{API}/demands/{data.b}/people").json()["people"]) == 1
    counts = {r["demand_id"]: r["allocated"] for r in authz_client.get(API).json()["rows"]}
    assert counts[data.a] == 0 and counts[data.b] == 1


def test_archiving_event_revokes_review_removal(authz_client, session, data):  # noqa: F811
    assert authz_client.post(data.url, json=_input(data.mel_eoi, data.a)).status_code == 204
    url = f"{API}/demands/{data.a}/people"
    capability = authz_client.get(url).json()["people"][0]["removal"]
    event = session.get(Event, data.event)
    event.is_active = False
    session.add(event)
    session.commit()
    response = authz_client.get(url)
    assert response.status_code == 200
    assert all(not row.get("removal") for row in response.json()["people"])
    assert (
        authz_client.post(
            data.url + "/bulk-remove",
            json={
                "target_id": data.a,
                "assignments": [
                    {"id": capability["assignment_id"], "version": capability["version"]}
                ],
            },
        ).status_code
        == 409
    )


def test_planner_sees_exact_guest_or_verified_placement_without_contact_details(
    authz_client,
    session,
    data,  # noqa: F811 (fixture)
    monkeypatch,
):
    monkeypatch.setattr(settings, "TOUR_EOI_INCLUDE_GUESTS", True)
    sample = session.get(TourEoiSubmission, data.adl)
    guest = TourEoiSubmission(
        remote_id=new_uuid(),
        centre_id=sample.centre_id,
        location_slug=sample.location_slug,
        form_id=new_uuid(),
        external_reference_id="",
        initials="",
        identity_mode="guest",
        guest_name="Example Visitor",
        availability="partial",
        remote_submitted_at=utc_now(),
        remote_updated_at=utc_now(),
        match_status="NOT_FOUND",
    )
    session.add(guest)
    session.commit()
    assert authz_client.post(data.url, json=_input(guest.id, data.a)).status_code == 204
    assert authz_client.post(data.url, json=_input(data.mel_eoi, data.b)).status_code == 204
    report = authz_client.get(API, params={"event_id": data.event}).json()["rows"]
    assert all(row["can_view_people"] and row["allocated"] == 1 for row in report)
    result = authz_client.get(f"{API}/demands/{data.a}/people")
    assert result.status_code == 200, result.text
    info = result.json()
    assert info["allocation_source"] == "tour_planner" and info["restricted_count"] == 0
    assert len(info["people"]) == 1 and info["people"][0]["display_name"] == "Example Visitor"
    editable = info["people"][0]["removal"]
    assert editable["host"] == "melbourne" and editable["version"] == 1
    assert editable["assignment_id"] != guest.id
    assert set(info["people"][0]) == {"display_name", "role", "centre_name", "removal"}
    assert guest.id not in result.text and data.mel_eoi not in result.text
    # An EOI whose identity/eligibility changes still occupies its saved place,
    # but we must not resolve a mutable record into the wrong name.
    guest.guest_name = "Changed name"
    session.add(guest)
    session.commit()
    result = authz_client.get(f"{API}/demands/{data.a}/people").json()
    assert result["people"] == [] and result["restricted_count"] == 1
