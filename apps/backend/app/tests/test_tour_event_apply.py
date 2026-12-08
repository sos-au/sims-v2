import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, timedelta
from threading import Barrier

import pytest
from fastapi import HTTPException
from sqlmodel import Session, create_engine, select

from app.models.audit_log import AuditLog
from app.models.base import new_uuid
from app.models.role_enum import Role
from app.models.sangat import Sangat, SangatStatus
from app.models.seva import Seva, SevaRole, SevaStatus
from app.models.seva_area import Event, SevaArea
from app.models.seva_demand import SevaDemand
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.tour_allocation import TourAllocation, TourAllocationRole, TourEventSevaDay
from app.models.tour_eoi import TourEoiQuestion, TourEoiSubmission
from app.services import tour_event_seva
from app.services.auth import get_effective_access
from app.tests.test_tour_allocation import _input, data  # noqa: F401
from app.tests.tour_eoi_support import user_with

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]
MON = date(2090, 4, 21)
TUE = MON + timedelta(days=1)
WED = MON + timedelta(days=2)
DAYS = [MON, TUE, WED]


@pytest.fixture
def scheduled(data, session):  # noqa: F811 -- imported pytest fixture
    event = session.get(Event, data.event)
    event.start_date, event.end_date = MON, WED
    target = session.get(SevaDemand, data.a)
    parent = session.get(SevaArea, target.seva_area_id)
    leaf = SevaArea(
        parent_centre_id=parent.parent_centre_id,
        parent_id=parent.id,
        event_type_id=parent.event_type_id,
        name="Host kitchen",
        code="HOST-KITCHEN",
        depth=2,
    )
    session.add(leaf)
    session.flush()
    target.seva_area_id = leaf.id
    session.add_all([event, target])
    for sid in (data.mel_eoi, data.adl):
        sub = session.get(TourEoiSubmission, sid)
        sub.availability = "yes"
        sub.unavailable_dates = []
        session.add(sub)
    session.commit()
    data.leaf = leaf.id
    data.access = get_effective_access(session, data.actor)
    return data


def planned(scheduled, authz_client, source):
    result = authz_client.post(scheduled.url, json=_input(source, scheduled.a))
    assert result.status_code == 204, result.text


def show(session, s, dates=DAYS):
    return tour_event_seva.preview(session, "melbourne", s.event, dates, s.access)


def apply(session, s, state):
    return tour_event_seva.confirm(
        session, "melbourne", s.event, state.dates, state.preview_token, s.access, s.actor
    )


def set_draft_role(session, source, role):
    draft = session.exec(select(TourAllocation).where(TourAllocation.submission_id == source)).one()
    draft.role = role
    session.add(draft)
    session.commit()


@pytest.mark.parametrize("availability", ["yes", "partial"])
def test_planner_dates_override_dated_eoi_answers_even_if_answers_change_before_saving(
    session, scheduled, authz_client, availability
):
    s = scheduled
    planned(s, authz_client, s.mel_eoi)
    sub = session.get(TourEoiSubmission, s.mel_eoi)
    sub.availability = availability
    sub.unavailable_dates = ["22 April 2090"]
    sub.answers = {"monday": False}
    session.add(
        TourEoiQuestion(
            centre_id=s.mel,
            location_slug="melbourne",
            form_id=sub.form_id,
            remote_id="monday",
            question_type="yes_no",
            prompt="Are you available on 21 April 2090?",
            position=1,
        )
    )
    session.add(sub)
    session.commit()
    state = show(session, s)
    assert state.rows[0].ready_dates == DAYS
    assert state.skipped_count == 0
    sub.answers = {"monday": True}
    sub.unavailable_dates = ["Friday"]
    session.add(sub)
    session.commit()
    assert apply(session, s, state).created_count == 3
    assert set(session.exec(select(TourEventSevaDay.service_date))) == set(DAYS)
    seva = session.exec(select(Seva)).one()
    assert (seva.start_date, seva.end_date) == (MON, WED)
    assert sub.answers == {"monday": True} and sub.unavailable_dates == ["Friday"]


def test_event_scoped_additive_retry_and_existing_ordinary_overlap(
    session, scheduled, authz_client
):
    s = scheduled
    planned(s, authz_client, s.mel_eoi)
    sub = session.get(TourEoiSubmission, s.mel_eoi)
    original = Seva(
        event_id=s.event,
        sevadar_id=sub.sevadar_id,
        seva_area_id=s.leaf,
        start_date=MON,
        end_date=TUE,
        comments="independent",
    )
    session.add(original)
    session.commit()
    state = show(session, s)
    assert state.ready_count == 3 and not session.exec(select(TourEventSevaDay)).all()
    assert apply(session, s, state).created_count == 3
    assert apply(session, s, state).model_dump() == {
        "created_count": 0,
        "already_assigned_count": 3,
        "skipped_count": 0,
        "replaced_count": 0,
    }
    roster = session.exec(select(TourEventSevaDay).order_by(TourEventSevaDay.service_date)).all()
    assert [day.seva_id for day in roster[:2]] == [original.id, original.id]
    assert all(day.display_name == sub.initials for day in roster)
    sevas = session.exec(select(Seva)).all()
    assert len(sevas) == 2 and any(r.start_date == WED and r.end_date == WED for r in sevas)
    assert (
        original.start_date == MON
        and original.end_date == TUE
        and original.comments == "independent"
    )
    assert (
        len(session.exec(select(AuditLog).where(AuditLog.action == "tour_allocation.apply")).all())
        == 1
    )


@pytest.mark.parametrize(
    ("role_status", "person_status"),
    [
        (SevadarStatus.PIPELINE, SangatStatus.ACTIVE),
        (SevadarStatus.ACTIVE, SangatStatus.UNREACHABLE_BY_PHONE),
        (SevadarStatus.ACTIVE, SangatStatus.LEFT_COUNTRY),
    ],
)
def test_melbourne_nonactive_match_publishes_event_days_without_creating_profile_seva(
    session, scheduled, authz_client, role_status, person_status
):
    s = scheduled
    planned(s, authz_client, s.mel_eoi)
    original = show(session, s, [MON])
    sub = session.get(TourEoiSubmission, s.mel_eoi)
    profile = session.get(Sevadar, sub.sevadar_id)
    person = session.get(Sangat, profile.sangat_id)
    profile.status, person.status = role_status, person_status
    session.add_all([profile, person])
    session.commit()

    with pytest.raises(HTTPException) as changed:
        apply(session, s, original)
    assert changed.value.status_code == 409
    reviewed = show(session, s, [MON])
    assert reviewed.rows[0].ready_dates == [MON] and not reviewed.skipped_count
    assert apply(session, s, reviewed).created_count == 1
    assert apply(session, s, reviewed).already_assigned_count == 1
    day = session.exec(select(TourEventSevaDay)).one()
    assert (day.service_date, day.sevadar_id, day.seva_id) == (MON, profile.id, None)
    assert not session.exec(select(Seva)).all()
    assert (profile.status, person.status) == (role_status, person_status)


def test_stale_preview_rollback_and_out_of_bounds(session, scheduled, authz_client):
    s = scheduled
    planned(s, authz_client, s.mel_eoi)
    state = show(session, s)
    target = session.get(SevaDemand, s.a)
    target.required_count += 1
    session.add(target)
    session.commit()
    with pytest.raises(HTTPException) as changed:
        apply(session, s, state)
    assert changed.value.status_code == 409
    with pytest.raises(HTTPException) as invalid:
        show(session, s, [WED + timedelta(days=1)])
    assert invalid.value.status_code == 422
    assert not session.exec(select(TourEventSevaDay)).all()
    assert not session.exec(select(Seva)).all()


def test_interstate_and_guest_have_event_days_without_local_seva(
    session, scheduled, authz_client, monkeypatch
):
    from app.core.config import settings
    from app.core.time import utc_now

    s = scheduled
    monkeypatch.setattr(settings, "TOUR_EOI_INCLUDE_GUESTS", True)
    visiting = session.get(TourEoiSubmission, s.adl)
    guest = TourEoiSubmission(
        remote_id=new_uuid(),
        form_id=visiting.form_id,
        centre_id=visiting.centre_id,
        location_slug="adelaide",
        identity_mode="guest",
        guest_name="Guest Visitor",
        external_reference_id="",
        initials="",
        availability="yes",
        unavailable_dates=[],
        match_status="NOT_FOUND",
        remote_submitted_at=utc_now(),
        remote_updated_at=utc_now(),
    )
    session.add(guest)
    session.commit()
    planned(s, authz_client, s.adl)
    planned(s, authz_client, guest.id)
    set_draft_role(session, guest.id, TourAllocationRole.SECOND_INCHARGE)
    state = show(session, s, [TUE])
    assert apply(session, s, state).created_count == 2
    days = session.exec(select(TourEventSevaDay)).all()
    assert {r.sevadar_id for r in days} == {None, visiting.sevadar_id}
    assert {r.submission_id: r.role for r in days} == {
        s.adl: TourAllocationRole.SEVADAR,
        guest.id: TourAllocationRole.SECOND_INCHARGE,
    }
    assert all(not r.seva_id and r.event_id == s.event and r.service_date == TUE for r in days)
    assert not session.exec(select(Seva)).all()


@pytest.mark.parametrize(
    "role", [SevaRole.HEAD_SEVADAR, SevaRole.THIRD_INCHARGE, SevaRole.SECONDARY]
)
def test_draft_role_is_previewed_and_copied_to_event_and_profile_seva(
    session, scheduled, authz_client, role
):
    s = scheduled
    planned(s, authz_client, s.mel_eoi)
    original = show(session, s, [MON])
    set_draft_role(session, s.mel_eoi, role)
    with pytest.raises(HTTPException) as changed:
        apply(session, s, original)
    assert changed.value.status_code == 409
    assert not session.exec(select(Seva)).all()
    reviewed = show(session, s, [MON])
    assert reviewed.rows[0].role == role
    assert apply(session, s, reviewed).created_count == 1
    assert apply(session, s, reviewed).already_assigned_count == 1
    assert session.exec(select(TourEventSevaDay)).one().role == role
    assert session.exec(select(Seva)).one().role == role
    set_draft_role(session, s.mel_eoi, TourAllocationRole.SECOND_INCHARGE)
    again = show(session, s, [MON])
    assert again.ready_count == again.already_assigned_count == 0
    assert "saved event role differs" in again.rows[0].skipped_dates[0].reason
    assert apply(session, s, again).created_count == 0
    assert session.exec(select(Seva)).one().role == role


def test_conflicting_manual_roles_are_reviewed_not_overwritten(session, scheduled, authz_client):
    s = scheduled
    planned(s, authz_client, s.mel_eoi)
    person = session.get(TourEoiSubmission, s.mel_eoi).sevadar_id
    original = show(session, s, [MON, TUE])
    session.add_all(
        [
            Seva(
                event_id=s.event,
                seva_area_id=s.leaf,
                sevadar_id=person,
                start_date=MON,
                end_date=TUE,
                role=SevaRole.SEVADAR,
            ),
            Seva(
                event_id=s.event,
                seva_area_id=s.leaf,
                sevadar_id=person,
                start_date=MON,
                end_date=MON,
                role=SevaRole.RELIEF_SEVADAR,
            ),
        ]
    )
    session.commit()
    with pytest.raises(HTTPException) as changed:
        apply(session, s, original)
    assert changed.value.status_code == 409
    review = show(session, s, [MON, TUE])
    assert review.rows[0].ready_dates == [TUE]
    assert review.rows[0].skipped_dates[0].date == MON
    assert "different role" in review.rows[0].skipped_dates[0].reason
    assert apply(session, s, review).created_count == 1
    day = session.exec(select(TourEventSevaDay)).one()
    linked = session.get(Seva, day.seva_id)
    linked.role = SevaRole.HEAD_SEVADAR
    session.add(linked)
    session.commit()
    replay = show(session, s, [TUE])
    assert replay.already_assigned_count == 0 and replay.skipped_count == 1
    assert apply(session, s, replay).created_count == 0
    assert {r.role for r in session.exec(select(Seva))} == {
        SevaRole.HEAD_SEVADAR,
        SevaRole.RELIEF_SEVADAR,
    }


def test_one_applicant_can_hold_different_roles_in_separate_areas(session, scheduled, authz_client):
    s = scheduled
    planned(s, authz_client, s.adl)
    set_draft_role(session, s.adl, TourAllocationRole.SECOND_INCHARGE)
    second = authz_client.post(s.url, json=_input(s.adl, s.b))
    assert second.status_code == 204, second.text
    preview = show(session, s, [MON])
    assert preview.ready_count == 2
    assert apply(session, s, preview).created_count == 2
    rows = session.exec(select(TourEventSevaDay)).all()
    assert {(row.seva_area_id, row.role) for row in rows} == {
        (s.leaf, SevaRole.SECOND_INCHARGE),
        (session.get(SevaDemand, s.b).seva_area_id, SevaRole.SEVADAR),
    }


def test_two_confirmations_and_draft_deletion_do_not_duplicate(
    session, scheduled, authz_client, tmp_path
):
    s = scheduled
    planned(s, authz_client, s.mel_eoi)
    state = show(session, s, [MON])
    path = tmp_path / "concurrent.sqlite3"
    session.commit()
    with closing(sqlite3.connect(path)) as target:
        session.connection().connection.driver_connection.backup(target)
    engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False})
    start = Barrier(2)

    def confirm_copy(_):
        with Session(engine) as db:
            start.wait(timeout=10)
            return apply(db, s, state).created_count

    try:
        with ThreadPoolExecutor(max_workers=2) as workers:
            assert sorted(workers.map(confirm_copy, range(2))) == [0, 1]
        with Session(engine) as db:
            assert len(db.exec(select(Seva)).all()) == 1
            db.delete(db.exec(select(TourAllocation)).one())
            db.commit()
            assert len(db.exec(select(TourEventSevaDay)).all()) == 1
    finally:
        engine.dispose()


def test_manual_change_to_published_seva_is_not_recreated_or_counted_as_live(
    session, scheduled, authz_client
):
    s = scheduled
    planned(s, authz_client, s.mel_eoi)
    state = show(session, s, [MON])
    assert apply(session, s, state).created_count == 1
    closed = session.exec(select(Seva)).one()
    closed.status = SevaStatus.CLOSED
    session.add(closed)
    session.commit()
    planned(s, authz_client, s.adl)
    target = session.get(SevaDemand, s.a)
    target.required_count = 1
    session.add(target)
    session.commit()
    new = show(session, s, [MON])
    assert new.already_assigned_count == 0 and new.ready_count == new.skipped_count == 1
    assert [d.reason for r in new.rows for d in r.skipped_dates] == [
        "The linked SIMS assignment changed; review the event roster."
    ]
    assert apply(session, s, new).created_count == 1
    assert session.exec(select(Seva)).one().status == SevaStatus.CLOSED


def test_missing_event_bounds_are_not_assumed(session, scheduled):
    event = session.get(Event, scheduled.event)
    event.end_date = None
    session.add(event)
    session.commit()
    with pytest.raises(HTTPException) as failure:
        show(session, scheduled)
    assert failure.value.status_code == 409


def test_host_coordinator_can_apply_without_directory_access_but_not_cross_host(
    session, scheduled, authz_client
):
    s = scheduled
    planned(s, authz_client, s.adl)
    coordinator = user_with(session, "publish@example.test", (Role.TOUR_COORDINATOR, s.mel))
    access = get_effective_access(session, coordinator.id)
    state = tour_event_seva.preview(session, "melbourne", s.event, [MON], access)
    assert state.rows[0].display_name == session.get(TourEoiSubmission, s.adl).initials
    assert (
        tour_event_seva.confirm(
            session, "melbourne", s.event, [MON], state.preview_token, access, coordinator.id
        ).created_count
        == 1
    )
    for action in (
        lambda: tour_event_seva.preview(session, "sydney", s.syd_event, [MON], access),
        lambda: tour_event_seva.confirm(
            session, "sydney", s.syd_event, [MON], state.preview_token, access, coordinator.id
        ),
    ):
        with pytest.raises(HTTPException) as outside:
            action()
        assert outside.value.status_code == 403
