"""Tour drafts are expressly scoped, revocable and cannot become live seva by accident."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, timedelta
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
from app.models.file import File
from app.models.role_enum import Role, permission_id, role_id
from app.models.sangat import GenderEnum, Sangat
from app.models.seva import Seva, SevaRole
from app.models.seva_area import (
    MASTER_TOUR_EVENT_TYPE_CODE,
    REGULAR_SEVA_EVENT_TYPE_CODE,
    Event,
    EventType,
    SevaArea,
)
from app.models.seva_demand import SevaDemand
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.tour_allocation import TourAllocation, TourEventSevaDay
from app.models.tour_eoi import TourEoiQuestion, TourEoiSubmission
from app.models.user import RolePermission
from app.services import tour_allocation, tour_eoi_sync
from app.services.auth import get_effective_access
from app.services.tour_availability_roster import get_roster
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


def _input(submission_id, target_id):
    return dict(submission_id=submission_id, target_id=target_id, notes="Team briefing")


def test_workspace_preserves_leaf_names_with_slashes_including_retired_targets(
    authz_client, session, data
):
    demand = session.get(SevaDemand, data.a)
    area = session.get(SevaArea, demand.seva_area_id)
    leaf_name = "Housekeeping - Toilets / Caretaker"
    leaf = SevaArea(
        name=leaf_name,
        code="TOILETS",
        depth=2,
        parent_centre_id=data.mel,
        event_type_id=area.event_type_id,
        parent_id=area.id,
    )
    session.add(leaf)
    session.flush()
    demand.seva_area_id = leaf.id
    session.add(demand)
    session.commit()

    assert authz_client.post(data.url, json=_input(data.adl, data.a)).status_code == 204
    response = authz_client.get(f"{BASE}/melbourne", params={"event_id": data.event})
    assert response.status_code == 200
    targets = {target["id"]: target for target in response.json()["targets"]}
    assert targets[data.b]["sub_area_name"] == "Parking"  # depth-1 leaf
    path = f"Kitchen / {leaf_name}"
    assert targets[data.a]["sub_area_name"] == leaf_name
    assert targets[data.a]["label"] == path
    (saved,) = response.json()["assignments"]
    assert (saved["sub_area_name"], saved["target_label"]) == (leaf_name, path)

    demand.deleted_at = utc_now()
    session.add(demand)
    session.commit()
    response = authz_client.get(f"{BASE}/melbourne", params={"event_id": data.event})
    assert response.status_code == 200
    assert data.a not in {target["id"] for target in response.json()["targets"]}
    (retired,) = response.json()["assignments"]
    assert (retired["sub_area_name"], retired["target_label"]) == (leaf_name, path)


def test_workspace_targets_carry_the_demand_note(authz_client, session, data):
    noted = session.get(SevaDemand, data.a)
    noted.notes = "  Bring own gloves  "
    session.add(noted)
    session.commit()
    response = authz_client.get(f"{BASE}/melbourne", params={"event_id": data.event})
    assert response.status_code == 200
    targets = {target["id"]: target for target in response.json()["targets"]}
    assert targets[data.a]["notes"] == "Bring own gloves"
    assert targets[data.b]["notes"] is None


def _date_question(session, submission, day, *, remote_id=None, **overrides):
    question = TourEoiQuestion(
        **(
            {
                "centre_id": submission.centre_id,
                "location_slug": submission.location_slug,
                "form_id": submission.form_id,
                "remote_id": remote_id or new_uuid(),
                "question_type": "yes_no",
                "prompt": f"Are you available on {day.isoformat()}?",
            }
            | overrides
        )
    )
    session.add(question)
    return question.remote_id


def test_workspace_availability_dates_are_scoped_to_current_source_forms(
    authz_client, session, data
):
    event = session.get(Event, data.event)
    days = [date(2027, 3, n) for n in range(1, 9)]
    event.start_date, event.end_date = days[0], days[-1]
    mel, adl, syd = (
        session.get(TourEoiSubmission, key) for key in (data.mel_eoi, data.adl, data.syd)
    )
    # Two independent mirrors reuse the same upstream form and question IDs.
    adl.form_id = mel.form_id
    shared_question = _date_question(session, mel, days[1])
    _date_question(session, adl, days[0], remote_id=shared_question)
    mel.availability = "yes"
    explicitly_no = _date_question(session, mel, days[2])
    excluded = _date_question(session, mel, days[3])
    mel.answers = {explicitly_no: "No", excluded: True}
    mel.unavailable_dates = [days[3].isoformat()]
    adl.answers, adl.unavailable_dates = {shared_question: True}, []
    _date_question(session, syd, days[4])  # Different destination.
    _date_question(session, mel, days[5], form_id=new_uuid())  # Superseded form.
    _date_question(session, adl, days[6], active=False)
    _date_question(session, adl, days[7], question_type="short_text")
    session.commit()

    response = authz_client.get(f"{BASE}/melbourne", params={"event_id": event.id})
    assert response.status_code == 200, response.text
    board = response.json()
    assert board["availability_dates"] == [d.isoformat() for d in days[:4]]
    assert {p["submission_id"]: p["available_dates"] for p in board["candidates"]} == {
        data.mel_eoi: [days[1].isoformat()],
        data.adl: [days[0].isoformat()],
    }


def test_workspace_availability_dates_keep_same_name_guests_and_latest_eoi_separate(
    authz_client, session, data, monkeypatch
):
    monkeypatch.setattr(settings, "TOUR_EOI_INCLUDE_GUESTS", True)
    event = session.get(Event, data.event)
    first, second, third = (date(2027, 3, n) for n in (1, 2, 3))
    event.start_date, event.end_date = first, third
    current = session.get(TourEoiSubmission, data.mel_eoi)
    questions = [_date_question(session, current, d) for d in (first, second, third)]
    current.answers, current.unavailable_dates = {questions[0]: True, questions[1]: False}, []
    earlier = current.remote_submitted_at - timedelta(days=1)
    previous = TourEoiSubmission(
        centre_id=current.centre_id,
        location_slug=current.location_slug,
        form_id=current.form_id,
        external_reference_id=current.external_reference_id,
        initials=current.initials,
        sevadar_id=current.sevadar_id,
        match_status="MATCHED",
        remote_id=new_uuid(),
        availability="yes",
        remote_submitted_at=earlier,
        remote_updated_at=earlier,
    )
    session.add(previous)
    guest_ids = []
    for answers in ({questions[1]: "Yes", questions[2]: "unsure"}, {questions[2]: True}):
        guest = TourEoiSubmission(
            centre_id=current.centre_id,
            location_slug=current.location_slug,
            form_id=current.form_id,
            remote_id=new_uuid(),
            external_reference_id="",
            initials="",
            match_status="NOT_FOUND",
            identity_mode="guest",
            guest_name="Same Name",
            availability="partial",
            answers=answers,
            remote_submitted_at=utc_now(),
            remote_updated_at=utc_now(),
        )
        session.add(guest)
        guest_ids.append(guest.id)
    session.commit()

    response = authz_client.get(f"{BASE}/melbourne", params={"event_id": event.id})
    assert response.status_code == 200, response.text
    board = response.json()
    assert board["availability_dates"] == [d.isoformat() for d in (first, second, third)]
    assert {p["submission_id"]: p["available_dates"] for p in board["candidates"]} == {
        data.mel_eoi: [first.isoformat()],
        data.adl: [],
        guest_ids[0]: [second.isoformat()],
        guest_ids[1]: [third.isoformat()],
    }


@pytest.mark.parametrize(
    ("initial", "revised"), [("HEAD_SEVADAR", "SECOND_INCHARGE"), ("THIRD_INCHARGE", "SECONDARY")]
)
def test_draft_roles_are_per_area_and_legacy_revisions_preserve_them(
    authz_client, session, data, initial, revised
):
    url = data.url
    bulk = {"submission_ids": [data.adl, data.mel_eoi], "target_id": data.a}
    assert (
        authz_client.post(
            url, json={**_input(data.adl, data.a), "role": "SECONDARY_BEFORE"}
        ).status_code
        == 422
    )
    for unsupported in ("SECONDARY_AFTER", "SECRETARY"):
        assert (
            authz_client.post(url + "/bulk", json={**bulk, "role": unsupported}).status_code == 422
        )
    assert authz_client.post(url + "/bulk", json={**bulk, "role": initial}).status_code == 204
    assert authz_client.post(url, json=_input(data.adl, data.b)).status_code == 204

    def get_plans():
        return authz_client.get(f"{BASE}/melbourne").json()["assignments"]

    plans = get_plans()
    assert {(row["submission_id"], row["target_id"], row["role"]) for row in plans} == {
        (data.adl, data.a, initial),
        (data.mel_eoi, data.a, initial),
        (data.adl, data.b, "SEVADAR"),
    }
    person = next(row for row in plans if row["submission_id"] == data.mel_eoi)
    edit = url + "/" + person["id"]
    body = {"target_id": data.a, "notes": "Retain existing role", "version": 1}
    assert authz_client.put(edit, json=body).status_code == 204
    assert next(row for row in get_plans() if row["id"] == person["id"])["role"] == initial
    assert (
        authz_client.put(edit, json={**body, "version": 2, "role": "CHAIRMAN"}).status_code == 422
    )
    assert authz_client.put(edit, json={**body, "version": 2, "role": revised}).status_code == 204
    assert next(row for row in get_plans() if row["id"] == person["id"])["role"] == revised
    log = session.exec(
        select(AuditLog).where(
            AuditLog.entity_id == person["id"],
            AuditLog.action == "tour_allocation.update",
            AuditLog.subject_version == 3,
        )
    ).one()
    assert (log.field, log.old_value, log.new_value) == ("role", initial, revised)


def test_perth_rejects_melbourne_only_extensions(authz_client, session, data, monkeypatch):
    perth = make_centre(session, "PER", "Perth")
    monkeypatch.setattr(settings, "TOUR_EOI_LOCATION_CENTRES", "perth:PER")
    event = Event(
        centre_id=perth.id,
        event_type_id=session.get(Event, data.event).event_type_id,
        name="Perth Tour",
    )
    session.add(event)
    session.commit()
    for role in ("THIRD_INCHARGE", "SECONDARY"):
        response = authz_client.post(
            f"{BASE}/perth/{event.id}/assignments",
            json={**_input(data.adl, data.a), "role": role},
        )
        assert response.status_code == 422
        assert "not available for Perth" in response.json()["detail"]


def test_sydney_extended_roles_flow_from_drafts_to_published_local_and_regional_seva(
    authz_client, session, data, monkeypatch
):
    monkeypatch.setattr(settings, "TOUR_EOI_LOCATION_CENTRES", "sydney:SYD,sydney-regional:SYD")
    monkeypatch.setattr(settings, "TOUR_EOI_INCLUDE_GUESTS", True)
    event = session.get(Event, data.syd_event)
    day = centre_today(session, event.centre_id) + timedelta(days=30)
    event.start_date = event.end_date = day
    area = SevaArea(
        parent_centre_id=event.centre_id,
        event_type_id=event.event_type_id,
        name="Sydney team",
        code="SYD-TEAM",
        depth=1,
    )
    leaf = SevaArea(
        parent_centre_id=event.centre_id,
        event_type_id=event.event_type_id,
        parent_id=area.id,
        name="Sydney desk",
        code="SYD-DESK",
        depth=2,
    )
    target = SevaDemand(event_id=event.id, seva_area_id=leaf.id, required_count=2)
    guest = TourEoiSubmission(
        centre_id=event.centre_id,
        location_slug="sydney-regional",
        identity_mode="guest",
        guest_name="Regional guest",
        initials="",
        external_reference_id="",
        availability="yes",
        match_status="NOT_FOUND",
        remote_id=new_uuid(),
        form_id=new_uuid(),
        remote_submitted_at=utc_now(),
        remote_updated_at=utc_now(),
    )
    question = TourEoiQuestion(
        centre_id=event.centre_id,
        location_slug="sydney-regional",
        form_id=guest.form_id,
        remote_id=new_uuid(),
        question_type="yes_no",
        prompt=f"Are you available for {day:%d %B %Y}?",
    )
    session.add_all([event, area, leaf, target, guest, question])
    session.commit()
    url = f"{BASE}/sydney/{event.id}"
    assignments = url + "/assignments"

    assert (
        authz_client.post(
            assignments,
            json={
                **_input(data.syd, target.id),
                "role": "THIRD_INCHARGE",
            },
        ).status_code
        == 204
    )
    assert (
        authz_client.post(
            assignments + "/bulk",
            json={
                "submission_ids": [guest.id],
                "target_id": target.id,
                "role": "SECONDARY_BEFORE",
            },
        ).status_code
        == 204
    )
    drafts = {
        p["submission_id"]: p for p in authz_client.get(f"{BASE}/sydney").json()["assignments"]
    }
    assert drafts[data.syd]["role"] == "THIRD_INCHARGE"
    assert drafts[guest.id]["role"] == "SECONDARY_BEFORE"
    edit = assignments + "/" + drafts[data.syd]["id"]
    body = {"target_id": target.id, "notes": "", "version": drafts[data.syd]["version"]}
    assert authz_client.put(edit, json={**body, "role": "NOT_A_ROLE"}).status_code == 422
    assert authz_client.put(edit, json={**body, "role": "NATIONAL_TREASURER"}).status_code == 204

    workbook = get_roster(
        session, "sydney", event, settings, get_effective_access(session, data.actor)
    )
    assert {row.locked[5] for row in workbook.rows} == {"National Treasurer", "Secondary (Before)"}
    dates = {"dates": [day.isoformat()]}
    preview = authz_client.post(url + "/event-seva/preview", json=dates)
    assert preview.status_code == 200, preview.text
    assert {r["role"] for r in preview.json()["rows"]} == {"NATIONAL_TREASURER", "SECONDARY_BEFORE"}
    confirm = authz_client.post(
        url + "/event-seva/confirm",
        json={
            **dates,
            "preview_token": preview.json()["preview_token"],
        },
    )
    assert confirm.status_code == 200 and confirm.json()["created_count"] == 2, confirm.text
    assert {d.submission_id: d.role.value for d in session.exec(select(TourEventSevaDay))} == {
        data.syd: "NATIONAL_TREASURER",
        guest.id: "SECONDARY_BEFORE",
    }
    assert session.exec(select(Seva.role)).one() == SevaRole.NATIONAL_TREASURER


def test_event_seva_roster_is_scoped_and_survives_draft_removal(authz_client, session, data):
    event = session.get(Event, data.event)
    day = centre_today(session, data.mel) + timedelta(days=30)
    target = session.get(SevaDemand, data.a)
    # A historical event-only assignment, without a draft or live EOI row.
    row = TourEventSevaDay(
        allocation_id=new_uuid(),
        submission_id=new_uuid(),
        source_location_slug="adelaide",
        display_name="A.D.",
        area_label="Kitchen",
        event_id=event.id,
        seva_area_id=target.seva_area_id,
        service_date=day,
        sevadar_id=data.adl_sevadar,
    )
    session.add(row)
    session.commit()
    roster = f"{BASE}/melbourne/{event.id}/event-seva"
    assert authz_client.get(roster).json()["items"][0]["display_name"] == "Test Adelaide"
    coordinator = user_with(session, "local-coord@example.test", (Role.TOUR_COORDINATOR, data.mel))
    authz_client.set_user(coordinator)
    assert authz_client.get(roster).json() == {
        "total": 1,
        "items": [
            {
                "id": row.id,
                "display_name": "A.D.",
                "source_location_slug": "adelaide",
                "seva_area_label": "Kitchen",
                "role": "SEVADAR",
                "service_date": day.isoformat(),
                "assignment_kind": "event_only",
                "needs_review": False,
            }
        ],
    }
    assert authz_client.get(roster, params={"offset": 1}).json() == {"total": 1, "items": []}
    assert authz_client.get(f"{BASE}/sydney/{data.syd_event}/event-seva").status_code == 403
    assert authz_client.get(f"{BASE}/melbourne/{data.syd_event}/event-seva").status_code == 404
    event.is_active = False
    session.add(event)
    session.commit()
    assert any(
        e["id"] == event.id for e in authz_client.get(f"{BASE}/melbourne/setup").json()["events"]
    )
    assert authz_client.get(roster).json()["total"] == 1


def test_event_seva_actions_require_permission_and_an_explicit_review(authz_client, session, data):
    event = session.get(Event, data.event)
    day = centre_today(session, data.mel) + timedelta(days=20)
    event.start_date = event.end_date = day
    session.add(event)
    session.commit()
    base = f"{BASE}/melbourne/{event.id}/event-seva"
    selected = {"dates": [day.isoformat()]}
    coordinator = user_with(session, "drafts@example.test", (Role.TOUR_COORDINATOR, data.mel))
    national = user_with(session, "publisher@example.test", (Role.NATIONAL_ADMIN, None))
    authz_client.set_user(coordinator)
    assert authz_client.get(f"{BASE}/melbourne").json()["can_publish_event_seva"]
    other = f"{BASE}/sydney/{data.syd_event}/event-seva"
    forged = f"{BASE}/melbourne/{data.syd_event}/event-seva"
    for url, expected in ((other, 403), (forged, 404)):
        assert authz_client.post(url + "/preview", json=selected).status_code == expected
        assert (
            authz_client.post(
                url + "/confirm", json={**selected, "preview_token": "a" * 64}
            ).status_code
            == expected
        )
    ordinary = user_with(session, "centre@example.test", (Role.CENTRE_ADMIN, data.mel))
    authz_client.set_user(ordinary)
    assert authz_client.post(base + "/preview", json=selected).status_code == 403
    assert (
        authz_client.post(
            base + "/confirm", json={**selected, "preview_token": "a" * 64}
        ).status_code
        == 403
    )
    authz_client.set_user(national)
    assert authz_client.get(f"{BASE}/melbourne").json()["can_publish_event_seva"]
    assert authz_client.post(base + "/confirm", json=selected).status_code == 422
    assert (
        authz_client.post(base + "/preview", json={"dates": [day.isoformat()] * 2}).status_code
        == 422
    )
    assert (
        authz_client.post(
            f"{BASE}/melbourne/{data.syd_event}/event-seva/preview", json=selected
        ).status_code
        == 404
    )
    preview = authz_client.post(base + "/preview", json=selected)
    assert preview.status_code == 200, preview.text
    assert preview.json()["ready_count"] == 0
    result = authz_client.post(
        base + "/confirm", json={**selected, "preview_token": preview.json()["preview_token"]}
    )
    assert result.status_code == 200 and result.json()["created_count"] == 0
    assert authz_client.get(base).json() == {"total": 0, "items": []}


@pytest.mark.parametrize("manual_change", ["role", "delete"])
def test_host_coordinator_can_apply_and_review_dated_seva(
    authz_client, session, data, manual_change
):
    event = session.get(Event, data.event)
    day = centre_today(session, data.mel) + timedelta(days=20)
    event.start_date = event.end_date = day
    demand = session.get(SevaDemand, data.a)
    leaf = SevaArea(
        name="Meal preparation",
        code="PREP",
        parent_id=demand.seva_area_id,
        parent_centre_id=data.mel,
        event_type_id=event.event_type_id,
        depth=2,
    )
    session.add(leaf)
    session.flush()
    demand.seva_area_id = leaf.id
    for id_ in (data.mel_eoi, data.adl):
        row = session.get(TourEoiSubmission, id_)
        row.availability = "yes"
        row.unavailable_dates = []
        session.add(row)
    session.add_all([event, demand])
    session.commit()

    authz_client.set_user(
        user_with(session, "operator@example.test", (Role.TOUR_COORDINATOR, data.mel))
    )
    base = f"{BASE}/melbourne/{event.id}/event-seva"
    for id_, role in ((data.mel_eoi, "HEAD_SEVADAR"), (data.adl, "SECOND_INCHARGE")):
        assert (
            authz_client.post(data.url, json={**_input(id_, data.a), "role": role}).status_code
            == 204
        )
    dates = {"dates": [day.isoformat()]}
    preview = authz_client.post(base + "/preview", json=dates)
    assert preview.status_code == 200 and preview.json()["ready_count"] == 2, preview.text
    assert {r["role"] for r in preview.json()["rows"]} == {"HEAD_SEVADAR", "SECOND_INCHARGE"}
    assert authz_client.get(base).json()["total"] == 0
    body = {**dates, "preview_token": preview.json()["preview_token"]}
    result = authz_client.post(base + "/confirm", json=body)
    assert result.status_code == 200 and result.json()["created_count"] == 2, result.text
    assert authz_client.post(base + "/confirm", json=body).json()["created_count"] == 0
    saved = authz_client.get(base).json()["items"]
    assert {(r["assignment_kind"], r["role"]) for r in saved} == {
        ("event_only", "SECOND_INCHARGE"),
        ("profile", "HEAD_SEVADAR"),
    }
    assert not any(r["needs_review"] for r in saved)
    assert next(r for r in saved if r["source_location_slug"] == "adelaide")["display_name"] == "T."
    assignment = session.exec(select(Seva).where(Seva.event_id == event.id)).one()
    assert assignment.role == SevaRole.HEAD_SEVADAR
    assert (assignment.start_date, assignment.end_date, assignment.seva_area_id) == (
        day,
        day,
        leaf.id,
    )
    if manual_change == "role":
        assignment.role = SevaRole.RELIEF_SEVADAR
    else:
        assignment.deleted_at = utc_now()
    session.add(assignment)
    session.commit()
    assert [
        r["assignment_kind"] for r in authz_client.get(base).json()["items"] if r["needs_review"]
    ] == ["profile"]


def test_event_seva_groups_consecutive_days_without_bridging_unselected_dates(
    authz_client, session, data
):
    event = session.get(Event, data.event)
    first = centre_today(session, data.mel) + timedelta(days=20)
    days = [first + timedelta(days=i) for i in range(5)]
    event.start_date, event.end_date = days[0], days[-1]
    demand = session.get(SevaDemand, data.a)
    leaf = SevaArea(
        name="Meal preparation",
        code="PREP",
        parent_id=demand.seva_area_id,
        parent_centre_id=data.mel,
        event_type_id=event.event_type_id,
        depth=2,
    )
    session.add(leaf)
    session.flush()
    demand.seva_area_id = leaf.id
    submission = session.get(TourEoiSubmission, data.mel_eoi)
    submission.availability = "yes"
    submission.unavailable_dates = [days[3].isoformat()]
    session.add_all([event, demand, submission])
    session.commit()

    assert authz_client.post(data.url, json=_input(data.mel_eoi, data.a)).status_code == 204
    url = f"{BASE}/melbourne/{event.id}/event-seva"
    selected_days = [days[0], days[1], days[3], days[4]]
    payload = {"dates": [day.isoformat() for day in reversed(selected_days)]}
    preview = authz_client.post(url + "/preview", json=payload)
    assert preview.status_code == 200, preview.text
    assert preview.json()["ready_count"] == 4
    assert preview.json()["skipped_count"] == 0
    body = {**payload, "preview_token": preview.json()["preview_token"]}
    result = authz_client.post(url + "/confirm", json=body)
    assert result.status_code == 200, result.text
    assert result.json()["created_count"] == 4
    assert authz_client.post(url + "/confirm", json=body).json()["created_count"] == 0

    assignments = session.exec(
        select(Seva).where(Seva.event_id == event.id).order_by(Seva.start_date)
    ).all()
    assert [(seva.start_date, seva.end_date) for seva in assignments] == [
        (days[0], days[1]),
        (days[3], days[4]),
    ]
    rows = session.exec(
        select(TourEventSevaDay)
        .where(TourEventSevaDay.event_id == event.id)
        .order_by(TourEventSevaDay.service_date)
    ).all()
    assert [(row.service_date, row.seva_id) for row in rows] == [
        (days[0], assignments[0].id),
        (days[1], assignments[0].id),
        (days[3], assignments[1].id),
        (days[4], assignments[1].id),
    ]


@pytest.mark.parametrize(
    "origin", ["published", "legacy_publication", "manual", "already_published"]
)
def test_changing_the_published_team_keeps_other_days_and_manual_seva(
    authz_client, session, data, origin
):
    event = session.get(Event, data.event)
    first = centre_today(session, data.mel) + timedelta(days=20)
    middle, last = first + timedelta(days=1), first + timedelta(days=2)
    event.start_date, event.end_date = first, last
    category = SevaArea(
        name="Tour",
        code="TOUR",
        depth=0,
        parent_centre_id=data.mel,
        event_type_id=event.event_type_id,
    )
    session.add(category)
    session.flush()
    team_ids = []
    for target_id, name in ((data.a, "Old team"), (data.b, "New team")):
        demand = session.get(SevaDemand, target_id)
        session.get(SevaArea, demand.seva_area_id).parent_id = category.id
        leaf = SevaArea(
            name=name,
            code=name,
            parent_id=demand.seva_area_id,
            parent_centre_id=data.mel,
            event_type_id=event.event_type_id,
            depth=2,
        )
        session.add(leaf)
        session.flush()
        demand.seva_area_id = leaf.id
        team_ids.append(leaf.id)
    old_team, new_team = team_ids
    submission = session.get(TourEoiSubmission, data.mel_eoi)
    submission.availability, submission.unavailable_dates = "yes", []
    if origin == "manual":
        session.add(
            Seva(
                sevadar_id=submission.sevadar_id,
                event_id=event.id,
                seva_area_id=old_team,
                start_date=first,
                end_date=last,
            )
        )
    session.commit()
    url = f"{BASE}/melbourne/{event.id}/event-seva"

    def preview(dates):
        chosen = {"dates": [day.isoformat() for day in dates]}
        response = authz_client.post(url + "/preview", json=chosen)
        assert response.status_code == 200, response.text
        return response.json(), {**chosen, "preview_token": response.json()["preview_token"]}

    assert authz_client.post(data.url, json=_input(data.mel_eoi, data.a)).status_code == 204
    (draft,) = authz_client.get(f"{BASE}/melbourne").json()["assignments"]
    initial_days = [middle] if origin == "legacy_publication" else [first, middle, last]
    _, payload = preview(initial_days)
    published = authz_client.post(url + "/confirm", json=payload)
    assert published.status_code == 200, published.text
    old = session.exec(select(Seva).where(Seva.event_id == event.id)).one()
    if origin == "legacy_publication":
        audit = session.exec(
            select(AuditLog).where(AuditLog.entity_id == old.id, AuditLog.action == "seva.create")
        ).one()
        audit.reason = None
        session.commit()

    assert authz_client.post(data.url, json=_input(data.mel_eoi, data.b)).status_code == 204
    both, both_payload = preview([middle])
    assert not any(row["replacements"] for row in both["rows"])
    if origin == "already_published":
        response = authz_client.post(url + "/confirm", json=both_payload)
        assert response.status_code == 200, response.text
    assert (
        authz_client.delete(data.url + "/" + draft["id"], params={"version": 1}).status_code == 204
    )

    review, payload = preview([middle])
    (row,) = review["rows"]
    assert [
        {"date": middle.isoformat(), "previous_area_label": "Tour / Kitchen / Old team"}
    ] == row["replacements"]
    assert authz_client.post(url + "/confirm", json=payload).status_code == 409
    result = authz_client.post(url + "/confirm", json={**payload, "confirm_replacements": True})
    assert result.status_code == 200, result.text
    assert result.json()["replaced_count"] == 1
    assert result.json()["created_count"] == (0 if origin == "already_published" else 1)

    live = session.exec(
        select(Seva)
        .where(Seva.event_id == event.id, Seva.deleted_at.is_(None))
        .order_by(Seva.start_date)
        .execution_options(populate_existing=True)
    ).all()
    assert [(s.start_date, s.end_date) for s in live if s.seva_area_id == new_team] == [
        (middle, middle)
    ]
    old_ranges = [(s.start_date, s.end_date) for s in live if s.seva_area_id == old_team]
    assert (
        old_ranges
        == {
            "published": [(first, first), (last, last)],
            "already_published": [(first, first), (last, last)],
            "legacy_publication": [],
            "manual": [(first, last)],
        }[origin]
    )
    profile_url = f"{API}/sevadars/{submission.sevadar_id}"
    manage = authz_client.get(profile_url + "/seva")
    assert manage.status_code == 200, manage.text
    assert {s["id"] for s in manage.json()} == {s.id for s in live}
    detail = authz_client.get(profile_url)
    assert detail.status_code == 200, detail.text
    assert sorted(s["sub_area"] for s in detail.json()["seva_history"]) == sorted(
        s["sub_area"] for s in manage.json()
    )
    if origin == "legacy_publication":
        assert authz_client.get(f"{API}/seva/{old.id}").status_code == 404
        session.refresh(old)
        assert old.status.value == "INACTIVE"
    roster = authz_client.get(url).json()["items"]
    assert [
        item["seva_area_label"] for item in roster if item["service_date"] == middle.isoformat()
    ] == ["Tour / Parking / New team"]
    retry, payload = preview([middle])
    assert retry["ready_count"] == 0
    assert authz_client.post(url + "/confirm", json=payload).json()["created_count"] == 0


def test_setup_only_lists_host_events_without_loading_applicants(
    authz_client, session, data, monkeypatch
):
    def unexpected(*args, **kwargs):
        pytest.fail("Setup must not query applicants or their history")

    monkeypatch.setattr(tour_allocation, "candidates", unexpected)
    setup_url = f"{BASE}/melbourne/setup"
    metadata = authz_client.get(setup_url)
    assert metadata.status_code == 200
    assert metadata.json() == {
        "configured_sources": ["melbourne", "adelaide"],
        "guest_feed_enabled": False,
        "events": [
            {
                "id": data.event,
                "name": "Melbourne Tour",
                "archived": False,
                "start_date": None,
                "end_date": None,
            }
        ],
        "event_id": data.event,
    }
    existing = session.get(Event, data.event)
    second = Event(centre_id=data.mel, event_type_id=existing.event_type_id, name="Second tour")
    session.add(second)
    session.commit()
    assert authz_client.get(setup_url).json()["event_id"] is None
    assert authz_client.get(f"{BASE}/melbourne").json()["candidates"] == []


def test_started_lists_only_active_tours_with_real_work(authz_client, session, data, monkeypatch):
    url = f"{BASE}/started"
    assert authz_client.post(data.url, json=_input(data.adl, data.a)).status_code == 204
    assert authz_client.post(data.url, json=_input(data.adl, data.b)).status_code == 204
    monkeypatch.setattr(tour_allocation, "candidates", lambda *_: pytest.fail("Loaded applicants"))
    expected = dict(
        host="melbourne",
        event_id=data.event,
        event_name="Melbourne Tour",
        placement_count=2,
        area_count=2,
    )
    assert authz_client.get(url).json() == [expected]  # empty Sydney is not started

    syd = session.get(Event, data.syd_event)
    area = SevaArea(
        name="Kitchen",
        code="KIT",
        depth=1,
        parent_centre_id=syd.centre_id,
        event_type_id=syd.event_type_id,
    )
    session.add(area)
    session.flush()
    later = utc_now() + timedelta(days=1)
    demand = SevaDemand(event_id=syd.id, seva_area_id=area.id, required_count=0, updated_at=later)
    session.add(demand)
    session.commit()
    sydney = dict(
        host="sydney", event_id=syd.id, event_name=syd.name, placement_count=0, area_count=1
    )
    assert authz_client.get(url).json() == [sydney, expected]
    # Placement edits also determine order. Equal timestamps sort deterministically by host.
    plan = session.exec(select(TourAllocation).where(TourAllocation.event_id == data.event)).first()
    plan.updated_at = later
    session.add(plan)
    session.commit()
    assert authz_client.get(url).json() == [expected, sydney]

    for target_id in (data.a, data.b):
        target = session.get(SevaDemand, target_id)
        target.deleted_at = later
        session.add(target)
    demand.deleted_at = later
    session.add(demand)
    session.commit()
    expected["area_count"] = 0
    assert authz_client.get(url).json() == [expected]  # keep surviving placements
    mel = session.get(Event, data.event)
    mel.end_date = centre_today(session, data.mel) - timedelta(days=1)
    session.add(mel)
    session.commit()
    assert authz_client.get(url).json() == []  # archived tours never appear here


def test_started_perth_excludes_non_host_non_master_and_inactive_events(
    authz_client, session, data
):
    perth = make_centre(session, "PER", "Perth")
    adelaide_id = session.get(TourEoiSubmission, data.adl).centre_id
    master = session.get(Event, data.event).event_type_id
    other = EventType(code="not-tour", name="Other")
    session.add(other)
    session.flush()
    for name, home, et, active in [
        ("Perth", perth.id, master, True),
        ("Inactive", perth.id, master, False),
        ("Regular", perth.id, other.id, True),
        ("Not a host", adelaide_id, master, True),
    ]:
        event = Event(centre_id=home, event_type_id=et, name=name, is_active=active)
        area = SevaArea(
            name="Kitchen", code=new_uuid(), depth=1, parent_centre_id=home, event_type_id=et
        )
        session.add_all([event, area])
        session.flush()
        session.add(SevaDemand(event_id=event.id, seva_area_id=area.id, required_count=1))
    session.commit()
    assert {(p["host"], p["event_name"]) for p in authz_client.get(f"{BASE}/started").json()} == {
        ("perth", "Perth"),
        ("melbourne", "Melbourne Tour"),
    }


def _headshot(session, sd):
    file = File(
        entity_type="sevadar",
        entity_id=sd.id,
        document_type="profile_photo",
        content_type="image/jpeg",
        storage_key="never-expose",
        size_bytes=50,
    )
    session.add(file)
    session.flush()
    sd.photo_file_id = file.id
    session.add(sd)
    session.commit()
    return file


@pytest.mark.parametrize("archived", [False, True])
def test_photo_only_for_readable_current_linked_headshot(authz_client, session, data, archived):
    sd = session.get(Sevadar, data.adl_sevadar)
    file = _headshot(session, sd)
    thumbnail = f"/api/v1/files/{file.id}?variant=thumbnail"
    for target in (data.a, data.b):
        assert authz_client.post(data.url, json=_input(data.adl, target)).status_code == 204
    if archived:
        event = session.get(Event, data.event)
        event.end_date = centre_today(session, data.mel) - timedelta(days=1)
        session.add(event)
        session.commit()

    def assert_photos(expected_candidate, expected_draft, *, eligible=True):
        result = authz_client.get(f"{BASE}/melbourne", params={"event_id": data.event})
        assert result.status_code == 200
        assert "never-expose" not in result.text and "_photo_profile_id" not in result.text
        board = result.json()
        assert {row["submission_id"]: row["photo_url"] for row in board["candidates"]} == (
            {} if archived else {data.adl: expected_candidate, data.mel_eoi: None}
        )
        assert len(board["assignments"]) == 2
        for row in board["assignments"]:
            assert row["eligible"] == eligible and row["photo_url"] == expected_draft
            if archived:
                assert row["attendance_12m"] is None  # archived drafts don't load live history
                assert row["existing_seva"] is None

    assert_photos(thumbnail, thumbnail)
    # The new EOI is still matched to the same readable profile, but the saved
    # placements no longer have a valid identity. Don't borrow its thumbnail.
    source = session.get(TourEoiSubmission, data.adl)
    original_form = source.form_id
    source.form_id = new_uuid()
    session.add(source)
    session.commit()
    assert_photos(thumbnail, None, eligible=False)
    source.form_id = original_form
    session.add(source)
    file.entity_id = new_uuid()  # A stale or crossed file pointer cannot reveal a thumbnail.
    session.add(file)
    session.commit()
    assert_photos(None, None)
    file.entity_id = sd.id
    session.add(file)
    grant = session.exec(
        select(RolePermission).where(
            RolePermission.role_id == role_id(Role.NATIONAL_ADMIN),
            RolePermission.permission_id == permission_id("sevadar.read"),
        )
    ).one()
    session.delete(grant)
    session.commit()
    # Reading profiles at the host does not authorize the applicant's SIMS home.
    authz_client.set_user(
        user_with(
            session,
            "host-only@example.test",
            (Role.NATIONAL_ADMIN, None),
            (Role.CENTRE_ADMIN, data.mel),
        )
    )
    assert_photos(None, None)


def test_sydney_visitor_profile_details_require_access_to_actual_home(authz_client, session, data):
    event = session.get(Event, data.syd_event)
    source = session.get(TourEoiSubmission, data.syd)
    visitor = make_sevadar(
        session,
        session.get(Centre, data.mel),
        821,
        "Private",
        "Visitor",
        status=SevadarStatus.ACTIVE,
        birth_year=1990,
    )
    home_record = session.get(Sangat, visitor.sangat_id)
    home_record.mobile = "0400000011"
    home_record.gender = GenderEnum.MALE
    source.external_reference_id, source.legacy_sevadar_id = "821", 821
    source.sevadar_id, source.initials = visitor.id, "P.V."
    area = SevaArea(
        name="Desk",
        code="SYD-DESK",
        depth=1,
        parent_centre_id=event.centre_id,
        event_type_id=event.event_type_id,
    )
    session.add_all([home_record, source, area])
    session.flush()
    demand = SevaDemand(event_id=event.id, seva_area_id=area.id, required_count=1)
    session.add(demand)
    session.commit()
    thumbnail = f"/api/v1/files/{_headshot(session, visitor).id}?variant=thumbnail"
    url = f"{BASE}/sydney/{event.id}/assignments"
    response = authz_client.post(url, json=_input(source.id, demand.id))
    assert response.status_code == 204, response.text

    def read():
        result = authz_client.get(f"{BASE}/sydney", params={"event_id": event.id})
        assert result.status_code == 200, result.text
        (candidate,) = result.json()["candidates"]
        (plan,) = result.json()["assignments"]
        assert candidate["source_centre_id"] == event.centre_id
        assert plan["eligible"] and plan["source_centre_name"] == "Sydney"
        return candidate, plan

    candidate, plan = read()
    assert candidate["display_name"] == plan["display_name"] == "Private Visitor"
    assert candidate["profile_centre_id"] == data.mel
    assert candidate["age"] and candidate["phone_number"] == "0400000011"
    assert candidate["gender"] == "M"
    assert candidate["photo_url"] == plan["photo_url"] == thumbnail

    # This planner can read profiles in Sydney, but not at the visitor's home.
    authz_client.set_user(
        user_with(
            session,
            "syd-planner@example.test",
            (Role.TOUR_COORDINATOR, event.centre_id),
            (Role.CENTRE_ADMIN, event.centre_id),
        )
    )
    candidate, plan = read()
    assert candidate["display_name"] == plan["display_name"] == "P.V."
    assert plan["photo_url"] is None
    assert all(
        candidate[key] is None
        for key in (
            "first_name",
            "last_name",
            "phone_number",
            "age",
            "gender",
            "attendance_12m",
            "existing_seva",
            "tour_seva_history",
            "photo_url",
            "profile_centre_id",
        )
    )


def test_workspace_attendance_distinguishes_missing_evidence_from_zero(authz_client, session, data):
    today = centre_today(session, data.mel)
    mel_profile = session.get(TourEoiSubmission, data.mel_eoi).sevadar_id
    assert authz_client.post(data.url, json=_input(data.adl, data.a)).status_code == 204

    def mark(person, day, **fields):
        row = SevadarAttendance(sevadar_id=person, centre_id=data.mel, business_day=day, **fields)
        session.add(row)
        session.flush()
        return row.id

    def check(expected):
        session.commit()
        response = authz_client.get(f"{BASE}/melbourne", params={"event_id": data.event})
        assert response.status_code == 200
        board = response.json()
        counts = {row["submission_id"]: row["attendance_12m"] for row in board["candidates"]}
        assert counts == {data.adl: expected, data.mel_eoi: 1}
        assert all(row["existing_seva"] == [] for row in board["candidates"])
        [draft] = board["assignments"]
        assert draft["submission_id"] == data.adl and draft["attendance_12m"] == expected
        assert draft["existing_seva"] == []

    # A matched profile, or another person's evidence, is not attendance evidence.
    mark(mel_profile, today)
    check(None)
    undated = mark(data.adl_sevadar, None)
    mark(data.adl_sevadar, today + timedelta(days=7))
    mark(data.adl_sevadar, today, deleted_at=utc_now())
    mark(data.adl_sevadar, today, void_reason="Incorrect check-in")
    mark(data.adl_sevadar, today, superseded_by_id=undated)
    check(None)
    # Adelaide applicants may have evidence at a different centre, including
    # recorded attendance entirely outside the twelve-month window.
    mark(data.adl_sevadar, today - timedelta(days=500))
    check(0)
    mark(data.adl_sevadar, today - timedelta(days=2))
    mark(data.adl_sevadar, today - timedelta(days=2))
    check(1)


def test_workspace_attendance_period_applies_to_candidates_and_eligible_drafts(
    authz_client, session, data, monkeypatch
):
    from app.api.routes import tour_allocation as routes

    today = date(2024, 3, 31)
    monkeypatch.setattr(routes, "centre_today", lambda _db, _centre: today)
    assert authz_client.post(data.url, json=_input(data.adl, data.a)).status_code == 204
    for day in [
        date(2022, 1, 1),
        date(2023, 5, 1),
        date(2024, 2, 28),
        date(2024, 2, 29),
        date(2024, 2, 29),  # repeated attendance on one business day counts once
        date(2024, 3, 1),
        today,
        date(2024, 4, 1),  # a future record must not leak into rolling presets
    ]:
        session.add(
            SevadarAttendance(sevadar_id=data.adl_sevadar, centre_id=data.mel, business_day=day)
        )
    session.commit()

    def check(expected, **params):
        res = authz_client.get(f"{BASE}/melbourne", params={"event_id": data.event, **params})
        assert res.status_code == 200, res.text
        board = res.json()
        counts = {p["submission_id"]: p["attendance_12m"] for p in board["candidates"]}
        assert counts == {data.adl: expected, data.mel_eoi: None}
        [draft] = board["assignments"]
        assert draft["submission_id"] == data.adl and draft["attendance_12m"] == expected

    check(5)
    check(4, attendance_period="6m")
    check(3, attendance_period="1m")  # March 31 rolls back to February 29
    check(2, attendance_period="custom", attendance_from="2024-02-28", attendance_to="2024-02-29")
    check(1, attendance_period="custom", attendance_from="2024-03-01", attendance_to="2024-03-01")
    check(0, attendance_period="custom", attendance_from="2024-03-02", attendance_to="2024-03-30")
    check(
        None, attendance_period="custom", attendance_from="2021-01-01", attendance_to="2021-12-31"
    )


def test_workspace_rejects_invalid_attendance_period_even_without_candidates(
    authz_client, session, data
):
    for sub in session.exec(select(TourEoiSubmission)):
        sub.availability = "no"
    session.commit()
    url = f"{BASE}/melbourne"
    assert authz_client.get(url).json()["candidates"] == []
    for params in [
        {"attendance_period": "3m"},
        {"attendance_period": "custom"},
        {"attendance_period": "custom", "attendance_from": "2024-04-01"},
        {"attendance_period": "custom", "attendance_to": "2024-04-01"},
        {
            "attendance_period": "custom",
            "attendance_from": "2024-04-02",
            "attendance_to": "2024-04-01",
        },
        {"attendance_from": "2024-04-01", "attendance_to": "2024-04-02"},
        {"attendance_period": "1m", "attendance_to": "2024-04-02"},
    ]:
        assert authz_client.get(url, params=params).status_code == 422, params


def test_allocation_history_requires_profile_read_at_home(authz_client, session, data):
    person = session.get(Sevadar, data.adl_sevadar)
    adelaide = session.get(TourEoiSubmission, data.adl).centre_id
    today = centre_today(session, adelaide)
    previous = today - timedelta(days=30)
    selected = session.get(Event, data.event)
    selected.name = f"Melbourne Tour {today.year + 1}"
    session.add(selected)
    person.birth_year = today.year - 42
    session.add(person)
    session.add(
        Seva(
            sevadar_id=person.id,
            event_id=data.syd_event,
            seva_area_id=session.get(SevaDemand, data.a).seva_area_id,
            start_date=previous,
        )
    )
    session.add(
        SevadarAttendance(
            sevadar_id=data.adl_sevadar,
            centre_id=data.mel,
            business_day=centre_today(session, data.mel),
        )
    )
    session.commit()

    def applicant(**params):
        result = authz_client.get(f"{BASE}/melbourne", params={"event_id": data.event, **params})
        assert result.status_code == 200
        return next(p for p in result.json()["candidates"] if p["submission_id"] == data.adl)

    visible = applicant()
    assert visible["last_tour_areas"] == ["Kitchen"]
    assert visible["tour_seva_history"] == [
        {"area": "Kitchen", "year": previous.year, "sub_areas": []}
    ]
    assert visible["attendance_12m"] == 1
    assert visible["age"] == 42 and "birth_year" not in visible
    session.delete(
        session.exec(
            select(RolePermission).where(
                RolePermission.role_id == role_id(Role.NATIONAL_ADMIN),
                RolePermission.permission_id == permission_id("sevadar.read"),
            )
        ).one()
    )
    session.commit()
    row = applicant()
    assert row["attendance_12m"] is None  # unavailable, not a recorded zero
    assert (
        applicant(
            attendance_period="custom",
            attendance_from=today.isoformat(),
            attendance_to=today.isoformat(),
        )["attendance_12m"]
        is None
    )
    assert row["age"] is None
    assert row["existing_seva"] is None and row["last_tour_seva"] is None
    assert row["last_tour_areas"] == []
    assert row["tour_seva_history"] is None


def test_allocation_demographics_use_profile_home_year_and_preserve_missing_data(
    authz_client, session, data, monkeypatch
):
    from app.api.routes import tour_allocation as routes

    # At a year boundary the profile's home, not the host event, sets the year.
    monkeypatch.setattr(
        routes,
        "centre_today",
        lambda _, centre_id: date(2027, 1, 1) if centre_id == data.mel else date(2026, 12, 31),
    )
    person = session.get(Sevadar, data.adl_sevadar)
    record = session.get(Sangat, person.sangat_id)
    person.birth_year = 2008
    record.gender = GenderEnum.FEMALE
    session.add_all([person, record])
    session.commit()
    response = authz_client.get(f"{BASE}/melbourne", params={"event_id": data.event})
    assert response.status_code == 200
    assert {
        row["submission_id"]: (row["age"], row["gender"]) for row in response.json()["candidates"]
    } == {data.adl: (18, "F"), data.mel_eoi: (None, None)}


def test_prior_tour_is_relative_to_selected_event_not_another_2026_seva(
    authz_client, session, data, monkeypatch
):
    from app.api.routes import tour_allocation as routes

    # Imported tours can be undated; the tour name is then authoritative for the year.
    monkeypatch.setattr(routes, "centre_today", lambda *args: date(2028, 1, 1))
    monkeypatch.setattr(tour_allocation, "centre_today", lambda *args: date(2026, 6, 1))
    current = session.get(Event, data.event)
    current.name = "Master Tour Melbourne 2026"
    prior = Event(
        centre_id=data.mel, event_type_id=current.event_type_id, name="Master Tour Melbourne 2025"
    )
    later = Event(
        centre_id=data.mel, event_type_id=current.event_type_id, name="Master Tour Melbourne 2027"
    )
    session.add_all([prior, current, later])
    session.commit()
    area = session.get(SevaDemand, data.a).seva_area_id
    for event in (prior, current, later):
        session.add(Seva(sevadar_id=data.adl_sevadar, seva_area_id=area, event_id=event.id))
    session.commit()
    for event, expected in ((current, prior), (later, current)):
        board = authz_client.get(f"{BASE}/melbourne", params={"event_id": event.id}).json()
        person = next(p for p in board["candidates"] if p["sevadar_id"] == data.adl_sevadar)
        assert person["last_tour_seva"]["event"] == expected.name
        assert person["last_tour_seva"]["year"] == int(expected.name[-4:])


def test_tour_history_uses_two_calendar_years_before_selected_event(
    authz_client, session, data, monkeypatch
):
    from app.api.routes import tour_allocation as routes

    monkeypatch.setattr(routes, "centre_today", lambda *args: date(2027, 12, 31))
    monkeypatch.setattr(tour_allocation, "centre_today", lambda *args: date(2026, 1, 1))
    selected = session.get(Event, data.event)
    selected.start_date = date(2027, 10, 1)
    scope = dict(centre_id=data.mel, event_type_id=selected.event_type_id)
    following = Event(**scope, name="Master Tour Melbourne 2028")  # undated legacy event
    unknown_year = Event(**scope, name="Undated Melbourne Tour")
    category = SevaArea(
        name="Tour only",
        code="TOUR_ONLY",
        depth=0,
        parent_centre_id=data.mel,
        event_type_id=selected.event_type_id,
    )
    sunday = EventType(code="SUNDAY", name="Sunday")
    session.add_all([selected, following, unknown_year, category, sunday])
    session.flush()
    kitchen = session.get(SevaDemand, data.a).seva_area_id
    parking = session.get(SevaDemand, data.b).seva_area_id
    leaves = [
        SevaArea(
            name=name,
            code=code,
            depth=2,
            parent_id=kitchen,
            parent_centre_id=data.mel,
            event_type_id=selected.event_type_id,
        )
        for name, code in [("Prep", "PREP"), ("Wash up", "WASH"), ("  wash  UP ", "WASH_OLD")]
    ]
    session.add_all(leaves)
    session.flush()
    prep, wash, duplicate = [leaf.id for leaf in leaves]
    for when, name, areas, event_type in [
        (date(2024, 12, 31), "Older tour", [parking], selected.event_type_id),
        (date(2025, 1, 1), "Start of window", [kitchen], selected.event_type_id),
        (
            None,
            "Master Tour 2026",
            [wash, prep, prep, duplicate, category.id],
            selected.event_type_id,
        ),
        (date(2026, 12, 31), "Another tour", [parking], selected.event_type_id),
        (date(2027, 1, 1), "Same-year earlier tour", [parking], selected.event_type_id),
        (date(2025, 2, 1), "Not a Master Tour", [parking], sunday.id),
    ]:
        event = Event(centre_id=data.mel, event_type_id=event_type, name=name, start_date=when)
        session.add(event)
        session.flush()
        for area_id in areas:
            session.add(Seva(sevadar_id=data.adl_sevadar, event_id=event.id, seva_area_id=area_id))
    session.commit()
    assert authz_client.post(data.url, json=_input(data.adl, data.b)).status_code == 204

    for event, expected in (
        (selected, [(2026, "Kitchen"), (2026, "Parking"), (2026, None), (2025, "Kitchen")]),
        (following, [(2027, "Parking"), (2026, "Kitchen"), (2026, "Parking"), (2026, None)]),
    ):
        response = authz_client.get(f"{BASE}/melbourne", params={"event_id": event.id})
        assert response.status_code == 200, response.text
        board = response.json()
        people = {row["submission_id"]: row for row in board["candidates"]}
        history = people[data.adl]["tour_seva_history"]
        assert [(entry["year"], entry["area"]) for entry in history] == expected
        for entry in history:
            assert entry["sub_areas"] == (
                ["Prep", "Wash up"] if entry["year"] == 2026 and entry["area"] == "Kitchen" else []
            )
        assert people[data.mel_eoi]["tour_seva_history"] == []
        if event.id == selected.id:
            [draft] = board["assignments"]
            assert draft["tour_seva_history"] == history
    unknown = authz_client.get(f"{BASE}/melbourne", params={"event_id": unknown_year.id})
    assert unknown.status_code == 200
    assert all(row["tour_seva_history"] is None for row in unknown.json()["candidates"])


def test_all_areas_from_one_latest_tour_in_workspace_and_draft(authz_client, session, data):
    today = centre_today(session, data.mel)
    selected = session.get(Event, data.event)
    selected.start_date = today + timedelta(days=30)
    session.add(selected)
    scope = dict(centre_id=data.mel, event_type_id=selected.event_type_id)
    prior = Event(**scope, name="Annual Tour")  # dates only recorded on individual assignments
    older = Event(**scope, name=prior.name, start_date=today - timedelta(days=20))
    future = Event(**scope, name="Next Tour", start_date=today + timedelta(days=15))
    session.add_all([prior, older, future])
    session.flush()

    def area(name, depth=1, parent_id=None):
        node = SevaArea(
            name=name,
            code=new_uuid(),
            parent_centre_id=data.mel,
            event_type_id=selected.event_type_id,
            depth=depth,
            parent_id=parent_id,
        )
        session.add(node)
        session.flush()
        return node.id

    kitchen = session.get(SevaDemand, data.a).seva_area_id
    parking = session.get(SevaDemand, data.b).seva_area_id
    hidden = area("Not part of this tour")
    for event, area_id, days, deleted in [
        (prior, area("Meals", 2, kitchen), -25, False),
        (prior, area("Snacks", 2, kitchen), -24, False),
        (prior, parking, -10, False),
        (prior, area("Relief"), None, False),  # another area on that same otherwise dated tour
        (prior, area("Master Tour", 0), -12, False),  # assignment, but no parent area recorded
        (older, hidden, -20, False),
        (selected, hidden, -2, False),
        (future, hidden, -1, False),
        (prior, hidden, -9, True),
        (prior, area("Pool"), -8, False),
    ]:
        session.add(
            Seva(
                sevadar_id=data.adl_sevadar,
                seva_area_id=area_id,
                event_id=event.id,
                start_date=today + timedelta(days=days) if days is not None else None,
                deleted_at=utc_now() if deleted else None,
            )
        )
    session.commit()
    saved = authz_client.post(data.url, json=_input(data.adl, data.b))
    assert saved.status_code == 204, saved.text
    response = authz_client.get(f"{BASE}/melbourne", params={"event_id": data.event})
    assert response.status_code == 200
    board = response.json()
    people = {row["submission_id"]: row for row in board["candidates"]}
    assert people[data.mel_eoi]["last_tour_areas"] == []  # no history, not a missing area
    [draft] = board["assignments"]
    person = people[data.adl]
    assert len(person["last_tour_areas"]) == 4
    assert set(person["last_tour_areas"]) == {"Kitchen", "Parking", "Relief", None}
    assert draft["last_tour_areas"] == person["last_tour_areas"]
    assert (
        draft["last_tour_seva"]
        == person["last_tour_seva"]
        == {
            "area": "Parking",
            "sub_area": None,
            "category": None,
            "role": "SEVADAR",
            "event": prior.name,
            "year": (today - timedelta(days=10)).year,
        }
    )


@pytest.mark.parametrize("change", ["resubmission", "legacy_id", "card_id"])
def test_verified_draft_identity_survives_resubmission_or_rematch(
    authz_client, session, data, change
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
    if change == "resubmission":
        # Both upstream and local submission UUIDs change. Only the source-local,
        # canonically equivalent verified ID remains, even after mirror deletion.
        feed[:] = [item(43, "4242", "T.E.")]
        board = sync()
        assert session.get(TourEoiSubmission, original_id) is None
        (applicant,) = board["candidates"]
        assert applicant["submission_id"] != original_id
    elif change == "legacy_id":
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
    else:
        # Without any change to the feed, a SIMS card can link an EOI-only
        # placement. Moving that card to a different person must not move the placement.
        for first_name in ("Test", "Terry"):
            person = make_sevadar(
                session, home, None, first_name, "Example", status=SevadarStatus.ACTIVE
            )
            person.card_id = feed[0]["external_reference_id"]
            session.add(person)
            session.commit()
            board = sync()
            (applicant,) = board["candidates"]
            assert applicant["sevadar_id"] == person.id
            if first_name == "Test":
                assert board["assignments"][0]["sevadar_id"] == person.id
                person.card_id = None
                session.add(person)
                session.commit()
    (plan,) = board["assignments"]
    assert not plan["eligible"]
    assert (
        authz_client.post(data.url, json=_input(applicant["submission_id"], data.a)).status_code
        == 409
    )
    assert (
        authz_client.delete(f"{data.url}/{plan['id']}?version={plan['version']}").status_code == 204
    )
    assert (
        authz_client.post(data.url, json=_input(applicant["submission_id"], data.a)).status_code
        == 204
    )


def test_plan_assign_move_delete_and_stale_source(authz_client, session, data):
    client = authz_client
    view = f"{BASE}/melbourne"
    board = client.get(view).json()
    assert board["event_id"] == data.event
    assert [e["id"] for e in board["events"]] == [data.event]
    assert {p["submission_id"] for p in board["candidates"]} == {data.adl, data.mel_eoi}
    assert {p["source_location_slug"] for p in board["candidates"]} == {"adelaide", "melbourne"}
    assert client.post(data.url, json=_input(data.adl, data.a)).status_code == 204
    assert client.post(data.url, json=_input(data.adl, data.a)).status_code == 409
    assert client.post(data.url, json=_input(data.adl, data.b)).status_code == 204
    board = client.get(view).json()
    first, second = board["assignments"]
    assert first["source_centre_name"] == "Adelaide"
    assert first["eligible"] and second["eligible"]
    assert all("kind" not in placement for placement in board["assignments"])
    url = f"{data.url}/{first['id']}"
    update = dict(target_id=data.a, notes="Revised", version=1)
    assert client.put(url, json=update).status_code == 204
    assert client.put(url, json=update).status_code == 409
    session.delete(session.get(TourEoiSubmission, data.adl))
    session.commit()
    board = client.get(view).json()
    assert all(not p["eligible"] for p in board["assignments"])
    assert all(p["source_location_slug"] == "adelaide" for p in board["assignments"])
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


def test_same_applicant_can_take_three_distinct_areas_and_not_the_same_area_twice(
    authz_client, session, data
):
    event = session.get(Event, data.event)
    area = SevaArea(
        name="Transport",
        code="TRN",
        depth=1,
        parent_centre_id=data.mel,
        event_type_id=event.event_type_id,
    )
    session.add(area)
    session.flush()
    third = SevaDemand(event_id=event.id, seva_area_id=area.id, required_count=3)
    session.add(third)
    session.commit()
    for target_id in (data.a, data.b, third.id):
        assert authz_client.post(data.url, json=_input(data.adl, target_id)).status_code == 204
    # Capacity still exists in the third area, but a second placement there is not allowed.
    assert authz_client.post(data.url, json=_input(data.adl, third.id)).status_code == 409
    assert (
        authz_client.post(
            data.url + "/bulk",
            json={"submission_ids": [data.mel_eoi, data.adl], "target_id": third.id},
        ).status_code
        == 409
    )
    board = authz_client.get(f"{BASE}/melbourne").json()
    assert {p["target_id"] for p in board["assignments"]} == {data.a, data.b, third.id}
    assert all(p["eligible"] for p in board["assignments"])
    assert all(t["assigned_count"] == 1 for t in board["targets"])
    first = next(p for p in board["assignments"] if p["target_id"] == data.a)
    assert (
        authz_client.put(
            f"{data.url}/{first['id']}", json={"target_id": third.id, "version": first["version"]}
        ).status_code
        == 409
    )


def test_replaced_capacity_cannot_create_a_second_placement_in_the_same_area(
    authz_client, session, data
):
    assert authz_client.post(data.url, json=_input(data.adl, data.a)).status_code == 204
    old = session.get(SevaDemand, data.a)
    old.deleted_at = utc_now()
    session.add(old)
    session.flush()
    new = SevaDemand(event_id=data.event, seva_area_id=old.seva_area_id, required_count=4)
    session.add(new)
    session.commit()
    assert authz_client.post(data.url, json=_input(data.adl, new.id)).status_code == 409
    (plan,) = authz_client.get(f"{BASE}/melbourne").json()["assignments"]
    # Retargeting the existing draft to the restored capacity remains possible.
    assert (
        authz_client.put(
            f"{data.url}/{plan['id']}", json={"target_id": new.id, "version": plan["version"]}
        ).status_code
        == 204
    )
    board = authz_client.get(f"{BASE}/melbourne").json()
    (moved,) = board["assignments"]
    assert moved["eligible"] and (moved["id"], moved["target_id"]) == (plan["id"], new.id)
    assert next(t["assigned_count"] for t in board["targets"] if t["id"] == new.id) == 1


@pytest.mark.parametrize("operation", ["single", "bulk", "move"])
def test_planning_over_demand_keeps_target_and_rejects_duplicates(authz_client, data, operation):
    client = authz_client
    view = f"{BASE}/melbourne"
    if operation == "bulk":
        body = dict(submission_ids=[data.adl, data.mel_eoi], target_id=data.b)
        assert client.post(f"{data.url}/bulk", json=body).status_code == 204
    else:
        assert client.post(data.url, json=_input(data.adl, data.b)).status_code == 204
        target = data.a if operation == "move" else data.b
        assert client.post(data.url, json=_input(data.mel_eoi, target)).status_code == 204
        if operation == "move":
            rows = client.get(view).json()["assignments"]
            row = next(p for p in rows if p["submission_id"] == data.mel_eoi)
            change = dict(target_id=data.b, notes="", version=row["version"])
            assert client.put(f"{data.url}/{row['id']}", json=change).status_code == 204

    assert client.post(data.url, json=_input(data.adl, data.b)).status_code == 409
    area = next(t for t in client.get(view).json()["targets"] if t["id"] == data.b)
    assert (area["assigned_count"], area["required_count"]) == (2, 1)


@pytest.mark.parametrize(
    ("people", "statuses", "rows"),
    [
        pytest.param(("adl", "adl"), [204, 409], 1, id="same-person"),
        pytest.param(("adl", "mel_eoi"), [204, 204], 2, id="different-people-over-demand"),
    ],
)
def test_two_writers_add_to_one_area(session, data, tmp_path, people, statuses, rows):
    # Two independent connections to a disposable copy of the seeded DB. Do
    # not use the single-connection in-memory API fixture for a concurrency test.
    path = tmp_path / "race.sqlite3"
    session.commit()
    with closing(sqlite3.connect(path)) as target:
        session.connection().connection.driver_connection.backup(target)
    engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False})
    start = Barrier(2)
    access = get_effective_access(session, data.actor)

    def allocate(person):
        with Session(engine) as db:
            start.wait(timeout=10)
            try:
                with tour_allocation.mutation(db, "melbourne", data.event, access) as (
                    event,
                    config,
                ):
                    tour_allocation.add(
                        db, "melbourne", event, [person], data.b, "", data.actor, config
                    )
                return 204
            except HTTPException as error:
                return error.status_code

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            ids = [getattr(data, person) for person in people]
            assert sorted(pool.map(allocate, ids)) == statuses
        with Session(engine) as db:
            assert len(db.exec(select(TourAllocation)).all()) == rows
    finally:
        engine.dispose()


def test_bulk_create_rejects_more_than_100_people(authz_client, session, data):
    body = dict(submission_ids=[data.adl] * 101, target_id=data.a)
    response = authz_client.post(f"{data.url}/bulk", json=body)
    assert response.status_code == 422
    [error] = response.json()["detail"]
    assert (error["type"], error["loc"]) == ("too_long", ["body", "submission_ids"])
    assert session.exec(select(TourAllocation)).first() is None


@pytest.mark.parametrize("remove_both", [False, True])
def test_bulk_remove_is_atomic_and_only_clears_requested_area_allocations(
    authz_client, session, data, remove_both
):
    for person, target in ((data.adl, data.a), (data.mel_eoi, data.a), (data.adl, data.b)):
        assert authz_client.post(data.url, json=_input(person, target)).status_code == 204
    # A real, independently allocated draft for another tour of the same host.
    event = Event(
        centre_id=data.mel,
        event_type_id=session.get(Event, data.event).event_type_id,
        name="Second Melbourne Tour",
    )
    session.add(event)
    session.flush()
    other_target = SevaDemand(
        event_id=event.id,
        seva_area_id=session.get(SevaDemand, data.a).seva_area_id,
        required_count=1,
    )
    session.add(other_target)
    session.commit()
    assert (
        authz_client.post(
            f"{BASE}/melbourne/{event.id}/assignments", json=_input(data.adl, other_target.id)
        ).status_code
        == 204
    )

    def snapshot():
        return {
            (p.submission_id, p.target_id): {"id": p.id, "version": p.version}
            for p in session.exec(select(TourAllocation)).all()
        }

    before = snapshot()
    first, second = before[data.adl, data.a], before[data.mel_eoi, data.a]
    url = data.url + "/bulk-remove"

    def remove(*items):
        return authz_client.post(url, json={"target_id": data.a, "assignments": list(items)})

    # The valid first row must survive rejection of any later row.
    for items, status in [
        ([first, {**second, "version": second["version"] + 1}], 409),
        ([first, before[data.adl, data.b]], 409),
        ([first, before[data.adl, other_target.id]], 404),
        ([first, first], 422),
        ([], 422),
    ]:
        assert remove(*items).status_code == status
        assert snapshot() == before

    selected = [first, second] if remove_both else [first]
    assert remove(*selected).status_code == 204
    assert snapshot() == {key: item for key, item in before.items() if item not in selected}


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
    body = dict(submission_ids=[data.adl, data.syd], target_id=data.a)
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
    assert all(p["existing_seva"] is None for p in people)
    assert all(p["age"] is None and p["gender"] is None for p in people)
    guest_id = next(p["submission_id"] for p in people if p["display_name"] == "Visiting Guest")
    assert authz_client.get(f"{BASE}/sydney").json()["candidates"] == []
    assert (
        authz_client.post(
            f"{BASE}/sydney/{data.syd_event}/assignments", json=_input(guest_id, data.b)
        ).status_code
        != 204
    )
    body = dict(submission_ids=sorted(expected_ids), target_id=data.a)
    assert authz_client.post(data.url + "/bulk", json=body).status_code == 204
    sync()
    board = authz_client.get(view).json()
    assert {p["submission_id"] for p in board["assignments"]} == expected_ids
    assert all(p["eligible"] and p["sevadar_id"] is None for p in board["assignments"])
    assert all(p["photo_url"] is None for p in board["assignments"])
    assert next(t["assigned_count"] for t in board["targets"] if t["id"] == data.a) == 2
    assert authz_client.post(data.url, json=_input(guest_id, data.b)).status_code == 204
    guest["availability"] = "no"
    sync()
    board = authz_client.get(view).json()
    assert guest_id not in {p["submission_id"] for p in board["candidates"]}
    withdrawn = [p for p in board["assignments"] if p["submission_id"] == guest_id]
    assert len(withdrawn) == 2 and all(not p["eligible"] for p in withdrawn)
    for plan in withdrawn:
        assert (
            authz_client.delete(f"{data.url}/{plan['id']}?version={plan['version']}").status_code
            == 204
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
    assert board["events"] == [
        {
            "id": data.event,
            "name": event.name,
            "archived": True,
            "start_date": None,
            "end_date": event.end_date.isoformat(),
        }
    ]
    assert not board["candidates"] and len(board["assignments"]) == 1
    assert authz_client.get(f"{BASE}/melbourne/setup").json()["events"] == board["events"]
    assert authz_client.get(f"{BASE}/melbourne").json()["event_id"] is None
    assert authz_client.post(data.url, json=_input(data.mel_eoi, data.b)).status_code == 409
    row = board["assignments"][0]
    assert authz_client.delete(f"{data.url}/{row['id']}?version=1").status_code == 409
    body = {"target_id": row["target_id"], "assignments": [{"id": row["id"], "version": 1}]}
    assert authz_client.post(data.url + "/bulk-remove", json=body).status_code == 409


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
        assert authz_client.post(data.url, json=_input(guest.id, data.b)).status_code == 409
    # The source changing to a different identity must never transfer this draft.
    guest.guest_name = "Different Visitor"
    session.add(guest)
    session.commit()
    changed = placement()
    assert not changed["eligible"] and changed["display_name"] != "Different Visitor"


def test_workspace_preserves_current_source_sub_areas_on_candidate_and_draft(
    authz_client, session, data
):
    home_id = session.get(TourEoiSubmission, data.adl).centre_id
    regular = EventType(code=REGULAR_SEVA_EVENT_TYPE_CODE, name="Regular Seva")
    session.add(regular)
    session.flush()
    event = Event(centre_id=home_id, event_type_id=regular.id, name="Adelaide Regular Seva")
    session.add(event)

    def node(name, code, parent=None):
        area = SevaArea(
            name=name,
            code=code,
            depth=parent.depth + 1 if parent else 0,
            parent_id=parent.id if parent else None,
            parent_centre_id=home_id,
            event_type_id=regular.id,
        )
        session.add(area)
        session.flush()
        return area

    transport = node("Transport", "TRN", node("Facilities", "FAC"))
    for area in (
        node("Driver / Escort", "DRV", transport),
        node("Dispatch", "DIS", transport),
        node("Transport", "TRN-TEAM", transport),
        transport,
    ):
        session.add(Seva(sevadar_id=data.adl_sevadar, event_id=event.id, seva_area_id=area.id))
    session.commit()

    assert authz_client.post(data.url, json=_input(data.adl, data.b)).status_code == 204
    response = authz_client.get(f"{BASE}/melbourne")
    assert response.status_code == 200
    board = response.json()
    person = next(p for p in board["candidates"] if p["submission_id"] == data.adl)
    (draft,) = board["assignments"]
    assert draft["existing_seva"] == person["existing_seva"]
    current_paths = {(s["category"], s["area"], s["sub_area"]) for s in person["existing_seva"]}
    leaves = ("Driver / Escort", "Dispatch", "Transport", None)
    assert current_paths == {("Facilities", "Transport", leaf) for leaf in leaves}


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
    missing = client.post(data.url, json=_input(data.mel_eoi, data.a))
    assert missing.status_code == 404
    assert missing.json()["detail"] == (
        "This area has no demand for this event. Reload the page and choose another area."
    )
    updated = client.get(f"{BASE}/melbourne").json()
    assert not any(t["id"] == data.a for t in updated["targets"])
    [plan] = updated["assignments"]
    assert plan["target_label"] == "Kitchen"
    assert (
        client.put(f"{data.url}/{plan['id']}", json={"target_id": data.b, "version": 1}).status_code
        == 204
    )


@pytest.mark.parametrize("role", [Role.CENTRE_ADMIN, Role.NATIONAL_VIEWER])
def test_rejects_non_planners(authz_client, session, data, role):
    principal = user_with(
        session, "user@example.test", (role, data.mel if role == Role.CENTRE_ADMIN else None)
    )
    authz_client.set_user(principal)
    assert authz_client.get(f"{BASE}/hosts").status_code == 403
    assert authz_client.get(f"{BASE}/started").status_code == 403
    assert authz_client.get(f"{BASE}/melbourne/setup").status_code == 403
    assert authz_client.get(f"{BASE}/melbourne").status_code == 403
    assert authz_client.post(data.url, json=_input(data.adl, data.a)).status_code == 403
    body = {"target_id": data.a, "assignments": [{"id": new_uuid(), "version": 1}]}
    assert authz_client.post(data.url + "/bulk-remove", json=body).status_code == 403


def test_coordinator_plans_only_for_their_host(authz_client, session, data):
    client = authz_client
    # Both hosts have work so an unfiltered catalogue would leak the Sydney plan.
    syd = session.get(Event, data.syd_event)
    area = SevaArea(
        name="Kitchen",
        code="KIT",
        depth=1,
        parent_centre_id=syd.centre_id,
        event_type_id=syd.event_type_id,
    )
    session.add(area)
    session.flush()
    target = SevaDemand(event_id=syd.id, seva_area_id=area.id, required_count=2)
    session.add(target)
    session.commit()
    syd_url = f"{BASE}/sydney/{syd.id}/assignments"
    assert client.post(syd_url, json=_input(data.syd, target.id)).status_code == 204
    (foreign_plan,) = client.get(f"{BASE}/sydney").json()["assignments"]
    assert set(client.get(f"{BASE}/hosts").json()) == {"melbourne", "sydney"}

    client.set_user(user_with(session, "mel-plan@example.test", (Role.TOUR_COORDINATOR, data.mel)))
    assert client.get(f"{BASE}/hosts").json() == ["melbourne"]
    assert [row["event_id"] for row in client.get(f"{BASE}/started").json()] == [data.event]
    assert client.get(f"{BASE}/melbourne/setup").json()["event_id"] == data.event
    board = client.get(f"{BASE}/melbourne").json()
    assert {r["submission_id"] for r in board["candidates"]} == {data.adl, data.mel_eoi}
    assert all(row["attendance_12m"] is None for row in board["candidates"])

    # Host checks apply independently of the destination, event, demand, EOI and draft IDs.
    for suffix in ("/setup", "", f"?event_id={data.event}"):
        assert client.get(f"{BASE}/sydney{suffix}").status_code == 403
    assert client.get(f"{BASE}/melbourne?event_id={syd.id}").status_code == 404
    assert client.post(syd_url, json=_input(data.syd, target.id)).status_code == 403
    assert (
        client.post(
            f"{syd_url}/bulk", json={"submission_ids": [data.syd], "target_id": target.id}
        ).status_code
        == 403
    )
    update = {"target_id": target.id, "version": 1, "notes": "Changed"}
    assert client.put(f"{syd_url}/{foreign_plan['id']}", json=update).status_code == 403
    assert client.delete(f"{syd_url}/{foreign_plan['id']}?version=1").status_code == 403
    assert (
        client.post(
            syd_url.replace("sydney", "melbourne"), json=_input(data.adl, data.a)
        ).status_code
        == 404
    )
    assert client.post(data.url, json=_input(data.adl, target.id)).status_code == 404
    assert client.post(data.url, json=_input(data.syd, data.a)).status_code == 409
    assert (
        client.post(
            f"{data.url}/bulk", json={"submission_ids": [data.adl, data.syd], "target_id": data.a}
        ).status_code
        == 409
    )
    assert client.put(f"{data.url}/{foreign_plan['id']}", json=update).status_code == 404
    assert client.delete(f"{data.url}/{foreign_plan['id']}?version=1").status_code == 404
    assert client.get(f"{BASE}/melbourne").json()["assignments"] == []

    # A host planner may place and remove an Adelaide applicant routed to Melbourne.
    assert client.post(data.url, json=_input(data.adl, data.a)).status_code == 204
    (draft,) = client.get(f"{BASE}/melbourne").json()["assignments"]
    assert (
        client.put(f"{data.url}/{draft['id']}", json={**update, "target_id": data.b}).status_code
        == 204
    )
    assert client.delete(f"{data.url}/{draft['id']}?version=2").status_code == 204
    assert (
        client.post(
            f"{data.url}/bulk",
            json={"submission_ids": [data.adl, data.mel_eoi], "target_id": data.a},
        ).status_code
        == 204
    )
    session.expire_all()
    untouched = session.get(TourAllocation, foreign_plan["id"])
    assert untouched.version == 1 and untouched.notes == "Team briefing"


def test_contributing_centre_does_not_confer_host_authority(authz_client, session, data):
    adelaide = session.get(TourEoiSubmission, data.adl).centre_id
    authz_client.set_user(
        user_with(session, "source@example.test", (Role.TOUR_COORDINATOR, adelaide))
    )
    assert authz_client.get(f"{BASE}/hosts").json() == []
    assert authz_client.get(f"{BASE}/started").json() == []
    assert authz_client.get(f"{BASE}/melbourne").status_code == 403
    assert authz_client.post(data.url, json=_input(data.adl, data.a)).status_code == 403


def test_remapping_two_hosts_to_one_centre_fails_closed_for_coordinator(
    authz_client, session, data, monkeypatch
):
    monkeypatch.setattr(
        settings, "TOUR_EOI_LOCATION_CENTRES", "melbourne:MEL,sydney:MEL,adelaide:ADL"
    )
    assert set(authz_client.get(f"{BASE}/hosts").json()) == {"melbourne", "sydney"}
    authz_client.set_user(
        user_with(session, "host-only@example.test", (Role.TOUR_COORDINATOR, data.mel))
    )
    assert authz_client.get(f"{BASE}/hosts").json() == []
    assert authz_client.get(f"{BASE}/started").json() == []
    for host in ("melbourne", "sydney"):
        assert authz_client.get(f"{BASE}/{host}/setup").status_code == 403
        assert authz_client.get(f"{BASE}/{host}").status_code == 403
        assert (
            authz_client.post(
                data.url.replace("melbourne", host), json=_input(data.adl, data.a)
            ).status_code
            == 403
        )


def test_coordinator_can_remove_withdrawn_draft_without_seeing_former_profile(
    authz_client, session, data
):
    client = authz_client
    client.set_user(user_with(session, "host-only@example.test", (Role.TOUR_COORDINATOR, data.mel)))
    assert client.post(data.url, json=_input(data.adl, data.a)).status_code == 204
    row = session.get(TourEoiSubmission, data.adl)
    row.access_active = False
    session.add(row)
    session.commit()
    board = client.get(f"{BASE}/melbourne").json()
    assert data.adl not in {p["submission_id"] for p in board["candidates"]}
    (draft,) = board["assignments"]
    assert not draft["eligible"]
    assert draft["display_name"] == f"Former applicant (EOI {data.adl[-8:]})"
    assert draft["sevadar_id"] is None and draft["photo_url"] is None
    assert client.delete(f"{data.url}/{draft['id']}?version={draft['version']}").status_code == 204


def test_coordinator_cannot_manage_contact_evidence_or_identity_links(authz_client, session, data):
    client = authz_client
    client.set_user(user_with(session, "mel-plan@example.test", (Role.TOUR_COORDINATOR, data.mel)))
    base = f"{BASE}/melbourne"
    import_body = {"location": "adelaide", "rows": [{"id": "120", "location": "adelaide"}]}
    confirm_body = {
        "location": "adelaide",
        "pairs": [
            {"submission_id": data.adl, "sevadar_id": data.adl_sevadar, "review_token": "0" * 64}
        ],
    }
    assert client.post(f"{base}/contacts/import", json=import_body).status_code == 403
    assert (
        client.post(
            f"{base}/contacts/upload",
            data={"location": "adelaide"},
            files={"file": ("contacts.csv", b"x")},
        ).status_code
        == 403
    )
    assert client.get(f"{base}/contacts/matches?location=adelaide").status_code == 403
    assert client.post(f"{base}/contacts/matches/confirm", json=confirm_body).status_code == 403
    assert client.get(f"{base}/guests").status_code == 403
    assert client.get(f"{base}/guests/{data.adl}/people?search=Test").status_code == 403
    assert (
        client.put(
            f"{base}/guests/{data.adl}/match",
            json={"revision": "0" * 64, "sevadar_id": data.adl_sevadar},
        ).status_code
        == 403
    )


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
    assert authz_client.get(f"{BASE}/melbourne/setup").status_code == 403
    assert authz_client.get(f"{BASE}/started").status_code == 403
    assert authz_client.get(f"{BASE}/melbourne").status_code == 403
    assert authz_client.post(data.url, json=_input(data.adl, data.a)).status_code == 403


@pytest.mark.parametrize("manual_seat", [False, True])
def test_two_full_teams_swap_only_when_both_seats_will_be_free(
    authz_client, session, data, manual_seat
):
    event = session.get(Event, data.event)
    day = centre_today(session, data.mel) + timedelta(days=20)
    event.start_date = event.end_date = day
    teams = {}
    for target_id in (data.a, data.b):
        demand = session.get(SevaDemand, target_id)
        team = SevaArea(
            name="Service",
            code=target_id[-8:],
            parent_id=demand.seva_area_id,
            parent_centre_id=data.mel,
            event_type_id=event.event_type_id,
            depth=2,
        )
        session.add(team)
        session.flush()
        demand.seva_area_id, demand.required_count = team.id, 1
        teams[target_id] = team.id
    local = session.get(TourEoiSubmission, data.mel_eoi)
    visitor = session.get(TourEoiSubmission, data.adl)
    for source in (local, visitor):
        source.availability, source.unavailable_dates = "yes", []
    if manual_seat:
        session.add(
            Seva(
                sevadar_id=local.sevadar_id,
                event_id=event.id,
                seva_area_id=teams[data.a],
                start_date=day,
                end_date=day,
            )
        )
    session.commit()
    url = f"{BASE}/melbourne/{event.id}/event-seva"
    dates = {"dates": [day.isoformat()]}
    for source, target_id in ((local, data.a), (visitor, data.b)):
        assert authz_client.post(data.url, json=_input(source.id, target_id)).status_code == 204
    preview = authz_client.post(url + "/preview", json=dates).json()
    assert preview["ready_count"] == 2
    body = {**dates, "preview_token": preview["preview_token"]}
    assert authz_client.post(url + "/confirm", json=body).json()["created_count"] == 2

    for draft in authz_client.get(f"{BASE}/melbourne").json()["assignments"]:
        assert authz_client.delete(f"{data.url}/{draft['id']}?version=1").status_code == 204
    for source, target_id in ((local, data.b), (visitor, data.a)):
        assert authz_client.post(data.url, json=_input(source.id, target_id)).status_code == 204
    preview = authz_client.post(url + "/preview", json=dates).json()
    assert preview["ready_count"] == (0 if manual_seat else 2)
    assert preview["skipped_count"] == (2 if manual_seat else 0)
    body = {**dates, "preview_token": preview["preview_token"], "confirm_replacements": True}
    result = authz_client.post(url + "/confirm", json=body)
    assert result.status_code == 200, result.text
    assert result.json()["replaced_count"] == (0 if manual_seat else 2)
    ledger = {
        row.submission_id: row.seva_area_id
        for row in session.exec(
            select(TourEventSevaDay).where(TourEventSevaDay.event_id == event.id)
        )
    }
    local_target, visitor_target = (data.a, data.b) if manual_seat else (data.b, data.a)
    assert ledger == {local.id: teams[local_target], visitor.id: teams[visitor_target]}
