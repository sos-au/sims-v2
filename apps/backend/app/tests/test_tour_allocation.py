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
from app.models.centre import Centre
from app.models.role_enum import Role, permission_id, role_id
from app.models.seva import Seva
from app.models.seva_area import MASTER_TOUR_EVENT_TYPE_CODE, Event, EventType, SevaArea
from app.models.seva_demand import SevaDemand
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.tour_allocation import TourAllocation
from app.models.tour_eoi import TourEoiSubmission
from app.models.user import RolePermission
from app.services import tour_allocation, tour_eoi_sync
from app.tests.tour_eoi_support import (
    API,
    configure,
    item,
    make_centre,
    make_sevadar,
    payload,
    transport_for,
    user_with,
)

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
        adl=submissions[0],
        mel_eoi=submissions[1],
        syd=submissions[2],
        adl_sevadar=people[0],
        a=targets[0],
        b=targets[1],
    )


def _input(submission_id, target_id, kind="primary"):
    return dict(submission_id=submission_id, target_id=target_id, kind=kind, notes="Team briefing")


@pytest.mark.parametrize("replace_submission", [True, False])
def test_verified_draft_identity_survives_resubmission_or_rematch(
    authz_client, session, data, replace_submission
):
    home = session.get(Centre, session.get(TourEoiSubmission, data.adl).centre_id)
    feed = [item(42, "004242", "T.E.")]

    def sync():
        def fetch(url, headers, timeout):
            slug = url.rsplit("=", 1)[-1]
            rows = feed if slug == "adelaide" else []
            return transport_for({**payload(rows), "location": slug})(url, headers, timeout)

        run = tour_eoi_sync.run_sync(session, fetch=fetch, trigger="SCHEDULED")
        assert run and run.status == "SUCCEEDED"
        return authz_client.get(f"{BASE}/melbourne").json()

    (original,) = sync()["candidates"]
    assert original["sevadar_id"] is None
    original_id = original["submission_id"]
    assert authz_client.post(data.url, json=_input(original_id, data.a)).status_code == 204
    if replace_submission:
        # Both upstream and local submission UUIDs change. Only the source-local,
        # canonically equivalent verified ID remains, even after mirror deletion.
        feed[:] = [item(43, "4242", "T.E.")]
        board = sync()
        assert session.get(TourEoiSubmission, original_id) is None
        (applicant,) = board["candidates"]
        assert applicant["submission_id"] != original_id
    else:
        # An interstate applicant later matches a new local record. If that local
        # record moves away and a different person takes its number, do not silently
        # repoint the plan based on the shared number/initials.
        first = make_sevadar(session, home, 4242, "Test", "Example", status=SevadarStatus.ACTIVE)
        assert sync()["assignments"][0]["sevadar_id"] == first.id
        first.simsv1_sevadar_id = 8000
        session.add(first)
        session.commit()
        next_person = make_sevadar(session, home, 4242, "Test", "Else", status=SevadarStatus.ACTIVE)
        board = sync()
        (applicant,) = board["candidates"]
        assert applicant["sevadar_id"] == next_person.id
    (plan,) = board["assignments"]
    assert not plan["eligible"]
    assert (
        authz_client.post(data.url, json=_input(applicant["submission_id"], data.b)).status_code
        == 409
    )
    assert (
        authz_client.delete(f"{data.url}/{plan['id']}?version={plan['version']}").status_code == 204
    )
    assert (
        authz_client.post(data.url, json=_input(applicant["submission_id"], data.b)).status_code
        == 204
    )


def test_plan_assign_move_delete_and_stale_source(authz_client, session, data):
    client = authz_client
    view = f"{BASE}/melbourne"
    board = client.get(view).json()
    assert board["event_id"] == data.event
    assert [e["id"] for e in board["events"]] == [data.event]
    assert {p["submission_id"] for p in board["candidates"]} == {data.adl, data.mel_eoi}
    assert client.post(data.url, json=_input(data.adl, data.a)).status_code == 204
    assert client.post(data.url, json=_input(data.adl, data.b)).status_code == 409
    assert client.post(data.url, json=_input(data.adl, data.a, "secondary")).status_code == 409
    assert client.post(data.url, json=_input(data.adl, data.b, "secondary")).status_code == 204
    assert client.post(data.url, json=_input(data.mel_eoi, data.b)).status_code == 409
    board = client.get(view).json()
    primary, secondary = board["assignments"]
    assert primary["source_centre_name"] == "Adelaide"
    assert primary["eligible"] and secondary["eligible"]
    url = f"{data.url}/{primary['id']}"
    update = dict(target_id=data.a, kind="primary", notes="Revised", version=1)
    assert client.put(url, json=update).status_code == 204
    assert client.put(url, json=update).status_code == 409
    session.delete(session.get(TourEoiSubmission, data.adl))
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
            assert sorted(pool.map(allocate, (data.adl, data.mel_eoi))) == [204, 409]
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
    body = dict(submission_ids=[data.adl, data.syd], target_id=data.a, kind="primary")
    assert client.post(f"{data.url}/bulk", json=body).status_code == 409
    assert session.exec(select(TourAllocation)).first() is None
    assert (
        client.post(
            f"{data.url}/bulk", json={**body, "submission_ids": [data.adl, data.mel_eoi]}
        ).status_code
        == 204
    )
    assert len(session.exec(select(TourAllocation)).all()) == 2


def test_sync_to_host_plan_without_a_local_person(authz_client, session, data, monkeypatch):
    """Adelaide's verified form and Tasmania's guest form both feed Melbourne."""
    make_centre(session, "HBA", "Hobart")
    monkeypatch.setattr(settings, "TOUR_EOI_INCLUDE_GUESTS", True)
    monkeypatch.setattr(
        settings, "TOUR_EOI_LOCATION_CENTRES", "melbourne:MEL,adelaide:ADL,tasmania:HBA,sydney:SYD"
    )
    # An unrelated Melbourne person even has the same legacy ID and initials.
    # Adelaide's response must not borrow their identity or attendance history.
    make_sevadar(session, session.get(Centre, data.mel), 4242, "Test", "Example")
    before = set(session.exec(select(Sevadar.id)))
    interstate = item(42, "4242", "T.E.")
    guest = {**item(42, "", ""), "identity_mode": "guest", "guest_name": "Visiting Guest"}
    feeds = {"melbourne": [], "adelaide": [interstate], "tasmania": [guest], "sydney": []}

    def fetch(url, headers, timeout):
        slug = url.rsplit("=", 1)[-1]
        return transport_for({**payload(feeds[slug]), "location": slug})(url, headers, timeout)

    def sync():
        run = tour_eoi_sync.run_sync(session, fetch=fetch, trigger="SCHEDULED")
        assert run is not None and run.status == "SUCCEEDED"

    view = f"{BASE}/melbourne"
    sync()
    board = authz_client.get(view).json()
    people = board["candidates"]
    assert len(people) == 2
    expected_ids = {p["submission_id"] for p in people}
    assert len(expected_ids) == 2  # upstream IDs can overlap across centres
    assert all(p["sevadar_id"] is None and p["attendance_12m"] is None for p in people)
    guest_id = next(p["submission_id"] for p in people if p["display_name"] == "Visiting Guest")
    assert authz_client.get(f"{BASE}/sydney").json()["candidates"] == []
    assert (
        authz_client.post(
            f"{BASE}/sydney/{data.syd_event}/assignments", json=_input(guest_id, data.b)
        ).status_code
        != 204
    )
    body = dict(submission_ids=sorted(expected_ids), target_id=data.a, kind="primary")
    assert authz_client.post(data.url + "/bulk", json=body).status_code == 204
    sync()
    board = authz_client.get(view).json()
    assert {p["submission_id"] for p in board["assignments"]} == expected_ids
    assert all(p["eligible"] and p["sevadar_id"] is None for p in board["assignments"])
    assert next(t["assigned_count"] for t in board["targets"] if t["id"] == data.a) == 2
    assert authz_client.post(data.url, json=_input(guest_id, data.b)).status_code == 409
    guest["availability"] = "no"
    sync()
    board = authz_client.get(view).json()
    assert guest_id not in {p["submission_id"] for p in board["candidates"]}
    plan = next(p for p in board["assignments"] if p["submission_id"] == guest_id)
    assert not plan["eligible"]
    assert (
        authz_client.delete(f"{data.url}/{plan['id']}?version={plan['version']}").status_code == 204
    )
    assert set(session.exec(select(Sevadar.id))) == before
    assert session.exec(select(Seva)).first() is None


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
    assert authz_client.post(data.url, json=_input(data.mel_eoi, data.b)).status_code == 409
    row = board["assignments"][0]
    assert authz_client.delete(f"{data.url}/{row['id']}?version=1").status_code == 409


def test_melbourne_only_database_can_plan_from_adelaide_form(authz_client, session, monkeypatch):
    configure(monkeypatch)
    monkeypatch.setattr(settings, "TOUR_EOI_LOCATION_CENTRES", "melbourne:MEL,adelaide:MEL")
    host = make_centre(session)
    make_sevadar(session, host, 5100, "Example", "Visitor", status=SevadarStatus.ACTIVE)
    authz_client.set_user(
        user_with(session, "coordinator@example.test", (Role.NATIONAL_ADMIN, None))
    )
    et = EventType(code=MASTER_TOUR_EVENT_TYPE_CODE, name="Example master tour")
    session.add(et)
    session.commit()
    event = Event(centre_id=host.id, event_type_id=et.id, name="Example Melbourne tour")
    area = SevaArea(
        name="Kitchen", code="KITCHEN", depth=1, parent_centre_id=host.id, event_type_id=et.id
    )
    session.add_all([event, area])
    session.commit()
    target = SevaDemand(event_id=event.id, seva_area_id=area.id, required_count=1)
    session.add(target)
    session.commit()

    def fetch(url, headers, timeout):
        slug = url.rsplit("=", 1)[-1]
        rows = [item(1, "5100", "E.V.")] if slug == "adelaide" else []
        return transport_for({**payload(rows), "location": slug})(url, headers, timeout)

    run = tour_eoi_sync.run_sync(session, fetch=fetch, trigger="SCHEDULED")
    assert run and run.status == "SUCCEEDED"
    assert session.exec(select(Centre.code)).all() == ["MEL"]
    view = f"{BASE}/melbourne"
    (candidate,) = authz_client.get(view).json()["candidates"]
    assert candidate["sevadar_id"] is None and candidate["source_centre_name"] == "Adelaide"
    post = authz_client.post(
        f"{view}/{event.id}/assignments", json=_input(candidate["submission_id"], target.id)
    )
    assert post.status_code == 204, post.text
    (plan,) = authz_client.get(view).json()["assignments"]
    assert (
        plan["eligible"] and plan["sevadar_id"] is None and plan["source_centre_name"] == "Adelaide"
    )
    # Even if the operator picks the visiting feed as the first reporting
    # source, the verified EOI must not get attributed to the local lookalike.
    monkeypatch.setattr(settings, "TOUR_EOI_LOCATION_CENTRES", "adelaide:MEL,melbourne:MEL")
    report = authz_client.get(f"{API}/tour-eoi/sevadars").json()
    assert report["items"] and all(r["sevadar_id"] is None for r in report["items"])


def test_optional_link_updates_existing_guest_placement_without_using_another_place(
    authz_client, session, data, monkeypatch
):
    monkeypatch.setattr(settings, "TOUR_EOI_INCLUDE_GUESTS", True)
    adl = session.get(Centre, session.get(TourEoiSubmission, data.adl).centre_id)
    person = make_sevadar(session, adl, 424, "Example", "Visitor", status=SevadarStatus.ACTIVE)
    guest = TourEoiSubmission(
        remote_id=new_uuid(),
        centre_id=adl.id,
        location_slug="adelaide",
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
    view = f"{BASE}/melbourne"
    assert authz_client.post(data.url, json=_input(guest.id, data.b)).status_code == 204

    def placement():
        board = authz_client.get(view).json()
        (plan,) = board["assignments"]
        assert plan["submission_id"] == guest.id
        assert next(t for t in board["targets"] if t["id"] == data.b)["assigned_count"] == 1
        return plan

    first = placement()
    reviews = f"{view}/guests"
    (record,) = authz_client.get(reviews).json()["items"]
    for linked_id in [person.id, None]:
        result = authz_client.put(
            f"{reviews}/{guest.id}/match",
            json={"sevadar_id": linked_id, "revision": record["revision"]},
        )
        assert result.status_code == 200, result.text
        record = result.json()
        saved = placement()
        assert saved["id"] == first["id"] and saved["eligible"] and saved["sevadar_id"] == linked_id
        assert authz_client.post(data.url, json=_input(guest.id, data.a)).status_code == 409
    # The source changing to a different identity must never transfer this draft.
    guest.guest_name = "Different Visitor"
    session.add(guest)
    session.commit()
    changed = placement()
    assert not changed["eligible"] and changed["display_name"] != "Different Visitor"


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
        session.add(
            SevadarAttendance(sevadar_id=data.adl_sevadar, centre_id=data.mel, business_day=day)
        )
    kitchen = Seva(
        sevadar_id=data.adl_sevadar, seva_area_id=target.seva_area_id, event_id=earlier.id
    )
    pool = SevaArea(
        name="Pool",
        code="POOL",
        depth=1,
        parent_centre_id=data.mel,
        event_type_id=event.event_type_id,
    )
    session.add_all([kitchen, pool])
    session.commit()
    session.add(Seva(sevadar_id=data.adl_sevadar, seva_area_id=pool.id, event_id=event.id))
    session.commit()
    board = client.get(f"{BASE}/melbourne").json()
    assert board["configured_sources"] == ["melbourne", "adelaide"]
    assert not board["guest_feed_enabled"]
    assert len(board["events"]) == 1
    row = next(r for r in board["candidates"] if r["sevadar_id"] == data.adl_sevadar)
    assert row["attendance_12m"] == 1
    assert [s["area"] for s in row["existing_seva"]] == ["Kitchen"]
    assert row["last_tour_seva"]["event"] == "Earlier Tour"
    assert client.post(data.url, json=_input(data.adl, data.a)).status_code == 204
    target.deleted_at = utc_now()
    session.add(target)
    session.commit()
    assert client.post(data.url, json=_input(data.mel_eoi, data.a)).status_code == 404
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
