"""Tour drafts are expressly scoped, revocable and cannot become live seva by accident."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import timedelta
from threading import Barrier
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlmodel import Session, create_engine, select

from app.core.config import settings
from app.core.time import centre_today, utc_now
from app.models.attendance import SevadarAttendance
from app.models.audit_log import AuditLog
from app.models.base import new_uuid
from app.models.role_enum import Role, permission_id, role_id
from app.models.seva import Seva
from app.models.seva_area import MASTER_TOUR_EVENT_TYPE_CODE, Event, EventType, SevaArea
from app.models.seva_demand import SevaDemand
from app.models.sevadar import SevadarStatus
from app.models.tour_allocation import TourAllocation
from app.models.tour_eoi import TourEoiSubmission
from app.models.user import RolePermission
from app.services import tour_allocation
from app.tests.tour_eoi_support import API, configure, make_centre, make_sevadar, user_with

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]
BASE = f"{API}/tour-eoi/allocation"


@pytest.fixture
def data(authz_client, session, monkeypatch):
    configure(monkeypatch)
    monkeypatch.setattr(
        settings, "TOUR_EOI_LOCATION_CENTRES", "melbourne:MEL,adelaide:ADL,sydney:SYD"
    )
    mel = make_centre(session)
    adl = make_centre(session, "ADL", "Adelaide")
    syd = make_centre(session, "SYD", "Sydney")
    actor = user_with(session, "planner@example.test", (Role.NATIONAL_ADMIN, None))
    authz_client.set_user(actor)
    et = EventType(code=MASTER_TOUR_EVENT_TYPE_CODE, name="Master Tour")
    session.add(et)
    session.commit()
    mel_event = Event(centre_id=mel.id, event_type_id=et.id, name="Melbourne Tour")
    syd_event = Event(centre_id=syd.id, event_type_id=et.id, name="Sydney Tour")
    session.add_all([mel_event, syd_event])
    session.commit()
    targets = []
    for name, capacity in (("Kitchen", 2), ("Parking", 1)):
        area = SevaArea(
            name=name, code=name.upper(), depth=1, parent_centre_id=mel.id, event_type_id=et.id
        )
        session.add(area)
        session.commit()
        demand = SevaDemand(event_id=mel_event.id, seva_area_id=area.id, required_count=capacity)
        session.add(demand)
        session.commit()
        targets.append(demand.id)
    people = []
    submissions = []
    for location, centre in (("adelaide", adl), ("melbourne", mel), ("sydney", syd)):
        p = make_sevadar(session, centre, 120, "Test", centre.name, status=SevadarStatus.ACTIVE)
        sub = TourEoiSubmission(
            remote_id=new_uuid(),
            centre_id=centre.id,
            location_slug=location,
            form_id=new_uuid(),
            external_reference_id="120",
            initials="T.",
            availability="partial",
            unavailable_dates=["Friday"],
            remote_submitted_at=utc_now(),
            remote_updated_at=utc_now(),
            sevadar_id=p.id,
            match_status="MATCHED",
        )
        session.add(sub)
        session.commit()
        submissions.append(sub.id)
        people.append(p.id)
    return SimpleNamespace(
        mel=mel.id,
        actor=actor.id,
        event=mel_event.id,
        syd_event=syd_event.id,
        url=f"{BASE}/melbourne/{mel_event.id}/assignments",
        adl=people[0],
        mel_person=people[1],
        syd=people[2],
        sub=submissions[0],
        a=targets[0],
        b=targets[1],
    )


def _input(sevadar_id, target_id, kind="primary"):
    return dict(sevadar_id=sevadar_id, target_id=target_id, kind=kind, notes="Team briefing")


def test_plan_assign_move_delete_and_stale_source(authz_client, session, data):
    client = authz_client
    view = f"{BASE}/melbourne"
    board = client.get(view).json()
    assert board["event_id"] == data.event
    assert [e["id"] for e in board["events"]] == [data.event]
    assert {p["sevadar_id"] for p in board["candidates"]} == {data.adl, data.mel_person}
    assert client.post(data.url, json=_input(data.adl, data.a)).status_code == 204
    assert client.post(data.url, json=_input(data.adl, data.b)).status_code == 409
    assert client.post(data.url, json=_input(data.adl, data.a, "secondary")).status_code == 409
    assert client.post(data.url, json=_input(data.adl, data.b, "secondary")).status_code == 204
    assert client.post(data.url, json=_input(data.mel_person, data.b)).status_code == 409
    board = client.get(view).json()
    primary, secondary = board["assignments"]
    assert primary["source_centre_name"] == "Adelaide"
    assert primary["eligible"] and secondary["eligible"]
    url = f"{data.url}/{primary['id']}"
    update = dict(target_id=data.a, kind="primary", notes="Revised", version=1)
    assert client.put(url, json=update).status_code == 204
    assert client.put(url, json=update).status_code == 409
    session.delete(session.get(TourEoiSubmission, data.sub))
    session.commit()
    board = client.get(view).json()
    assert all(not p["eligible"] for p in board["assignments"])
    assert client.put(url, json={**update, "version": 2}).status_code == 409
    assert client.delete(f"{url}?version=1").status_code == 409
    assert client.delete(f"{url}?version=2").status_code == 204
    assert len(client.get(view).json()["assignments"]) == 1
    assert session.exec(select(Seva)).first() is None
    assert {a.action for a in session.exec(select(AuditLog)).all()} >= {
        "tour_allocation.create",
        "tour_allocation.update",
        "tour_allocation.remove",
    }


def test_two_writers_cannot_take_the_last_place(session, data, tmp_path):
    # Two independent connections to a disposable copy of the seeded DB. Do
    # not use the single-connection in-memory API fixture for a concurrency test.
    path = tmp_path / "race.sqlite3"
    session.commit()
    with closing(sqlite3.connect(path)) as target:
        session.connection().connection.driver_connection.backup(target)
    engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False})
    start = Barrier(2)

    def allocate(person):
        with Session(engine) as db:
            start.wait(timeout=10)
            try:
                with tour_allocation.mutation(db, "melbourne", data.event) as event:
                    tour_allocation.add(
                        db, "melbourne", event, [person], data.b, "primary", "", data.actor
                    )
                return 204
            except HTTPException as error:
                return error.status_code

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(allocate, (data.adl, data.mel_person))) == [204, 409]
        with Session(engine) as db:
            assert len(db.exec(select(TourAllocation)).all()) == 1
    finally:
        engine.dispose()


def test_scope_and_atomic_bulk(authz_client, session, data):
    client = authz_client
    valid = _input(data.adl, data.a)
    assert client.get(f"{BASE}/sydney?event_id={data.event}").status_code == 404
    assert client.post(data.url.replace("melbourne", "sydney"), json=valid).status_code == 404
    assert client.post(data.url, json=_input(data.syd, data.a)).status_code == 409
    assert (
        client.post(
            f"{BASE}/sydney/{data.syd_event}/assignments", json=_input(data.syd, data.a)
        ).status_code
        == 404
    )
    body = dict(sevadar_ids=[data.adl, data.syd], target_id=data.a, kind="primary")
    assert client.post(f"{data.url}/bulk", json=body).status_code == 409
    assert session.exec(select(TourAllocation)).first() is None
    assert (
        client.post(
            f"{data.url}/bulk", json={**body, "sevadar_ids": [data.adl, data.mel_person]}
        ).status_code
        == 204
    )
    assert len(session.exec(select(TourAllocation)).all()) == 2


def test_archived_event_keeps_draft_history_but_rejects_edits(authz_client, session, data):
    assert authz_client.post(data.url, json=_input(data.adl, data.a)).status_code == 204
    event = session.get(Event, data.event)
    event.end_date = centre_today(session, data.mel) - timedelta(days=1)
    session.add(event)
    session.commit()
    board = authz_client.get(f"{BASE}/melbourne", params={"event_id": data.event}).json()
    assert board["events"] == [{"id": data.event, "name": event.name, "archived": True}]
    assert not board["candidates"] and len(board["assignments"]) == 1
    assert authz_client.get(f"{BASE}/melbourne").json()["event_id"] is None
    assert authz_client.post(data.url, json=_input(data.mel_person, data.b)).status_code == 409
    row = board["assignments"][0]
    assert authz_client.delete(f"{data.url}/{row['id']}?version=1").status_code == 409


def test_evidence_and_capacity_withdrawal(authz_client, session, data):
    client = authz_client
    event = session.get(Event, data.event)
    target = session.get(SevaDemand, data.a)
    today = centre_today(session, data.mel)
    earlier = Event(
        centre_id=data.mel,
        event_type_id=event.event_type_id,
        name="Earlier Tour",
        end_date=today - timedelta(days=365),
    )
    session.add(earlier)
    session.commit()
    for day in [today, today, today - timedelta(days=500)]:
        session.add(SevadarAttendance(sevadar_id=data.adl, centre_id=data.mel, business_day=day))
    kitchen = Seva(sevadar_id=data.adl, seva_area_id=target.seva_area_id, event_id=earlier.id)
    pool = SevaArea(
        name="Pool",
        code="POOL",
        depth=1,
        parent_centre_id=data.mel,
        event_type_id=event.event_type_id,
    )
    session.add_all([kitchen, pool])
    session.commit()
    session.add(Seva(sevadar_id=data.adl, seva_area_id=pool.id, event_id=event.id))
    session.commit()
    board = client.get(f"{BASE}/melbourne").json()
    assert board["configured_sources"] == ["melbourne", "adelaide"]
    assert not board["guest_feed_enabled"]
    assert len(board["events"]) == 1
    row = next(r for r in board["candidates"] if r["sevadar_id"] == data.adl)
    assert row["attendance_12m"] == 1
    assert [s["area"] for s in row["existing_seva"]] == ["Kitchen"]
    assert row["last_tour_seva"]["event"] == "Earlier Tour"
    assert client.post(data.url, json=_input(data.adl, data.a)).status_code == 204
    target.deleted_at = utc_now()
    session.add(target)
    session.commit()
    assert client.post(data.url, json=_input(data.mel_person, data.a)).status_code == 404
    updated = client.get(f"{BASE}/melbourne").json()
    assert not any(t["id"] == data.a for t in updated["targets"])
    [plan] = updated["assignments"]
    assert plan["target_label"] == "Kitchen"
    assert (
        client.put(
            f"{data.url}/{plan['id']}", json={"target_id": data.b, "kind": "primary", "version": 1}
        ).status_code
        == 204
    )


@pytest.mark.parametrize("role", [Role.CENTRE_ADMIN, Role.NATIONAL_VIEWER])
def test_rejects_non_planners(authz_client, session, data, role):
    principal = user_with(
        session, "user@example.test", (role, data.mel if role == Role.CENTRE_ADMIN else None)
    )
    authz_client.set_user(principal)
    assert authz_client.get(f"{BASE}/melbourne").status_code == 403
    assert authz_client.post(data.url, json=_input(data.adl, data.a)).status_code == 403


@pytest.mark.parametrize("permission", ["tour.manage", "tour_eoi.read"])
def test_requires_explicit_tour_permissions(authz_client, session, data, permission):
    grant = session.exec(
        select(RolePermission).where(
            RolePermission.permission_id == permission_id(permission),
            RolePermission.role_id == role_id(Role.NATIONAL_ADMIN),
        )
    ).one()
    session.delete(grant)
    session.commit()
    assert authz_client.get(f"{BASE}/melbourne").status_code == 403
    assert authz_client.post(data.url, json=_input(data.adl, data.a)).status_code == 403
