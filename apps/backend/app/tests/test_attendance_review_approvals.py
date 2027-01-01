"""Approving, rejecting and listing queued manual attendance entries."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, select

from app.core.time import utc_now
from app.models.attendance import SevadarAttendance
from app.models.attendance_review import (
    AttendanceReviewEntry,
    AttendanceReviewEntryRead,
    ReviewRoute,
    ReviewStatus,
)
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.system_setting import SystemSetting
from app.models.user import User
from app.services import attendance_review as review_service
from app.services.display_time import display_date
from app.tests.test_attendance_review_rules import (
    API,
    MELBOURNE,
    REASON,
    _attendance_rows,
    _audit,
    _centre,
    _centre_today,
    _operator,
    _past_session,
    _recorder,
    _sevadar,
    _stored_row,
    _submit,
    _system_role_user,
    enable_review_limits,
)

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]
BASE = f"{API}/attendance/review-entries"
SETTINGS = f"{API}/attendance/review-settings"


def _approver(session: Session, centre_id: str, name: str = "approver") -> User:
    user = _operator(session, centre_id, {"attendance.approve", "attendance.read"}, name)
    user.first_name = name.title()
    user.last_name = "Approver"
    session.add(user)
    session.commit()
    return user


def _queue(
    client, session: Session, centre: Centre, sevadar: Sevadar, submitter: User, days_back: int = 15
) -> dict:
    enable_review_limits(session)
    client.set_user(submitter)
    response = _submit(client, sevadar, {**_past_session(days_back), "reason": REASON})
    assert response.status_code == 201, response.text
    return response.json()


def _insert_entry(session: Session, centre: Centre, sevadar: Sevadar, submitter: User) -> None:
    day = _centre_today() - timedelta(days=15)
    start = datetime(day.year, day.month, day.day, 0, tzinfo=UTC)
    session.add(
        AttendanceReviewEntry(
            centre_id=centre.id,
            sevadar_id=sevadar.id,
            start_time=start,
            event_time=start,
            business_day=day,
            reason=REASON,
            days_back=15,
            limit_days=10,
            back_dated=True,
            over_daily_cap=False,
            daily_count=0,
            daily_cap=10,
            route=ReviewRoute.QUEUED.value,
            status=ReviewStatus.PENDING.value,
            requested_by=submitter.id,
        )
    )
    session.commit()


def _approve(client, entry: dict, version: int | None = None):
    return client.post(
        f"{BASE}/{entry['id']}/approve", json={"row_version": version or entry["row_version"]}
    )


def _reject(client, entry: dict, note: str = "Not seen on the roster.", version: int | None = None):
    return client.post(
        f"{BASE}/{entry['id']}/reject",
        json={"row_version": version or entry["row_version"], "note": note},
    )


def _stored(session: Session, entry_id: str) -> AttendanceReviewEntry:
    session.expire_all()
    stored = session.get(AttendanceReviewEntry, entry_id)
    assert stored is not None
    return stored


def test_approve_writes_row_as_submitter_with_back_dated_flag(authz_client, session: Session):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    submitter = _recorder(session, centre.id)
    approver = _approver(session, centre.id)
    entry = _queue(authz_client, session, centre, sevadar, submitter)
    authz_client.set_user(approver)

    response = _approve(authz_client, entry)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["status"] == "APPROVED"
    assert payload["decided_by"] == approver.id
    assert payload["row_version"] == 2
    [row] = _attendance_rows(session, sevadar)
    assert payload["attendance_id"] == row.id
    assert row.created_by == submitter.id
    assert row.manual_reason == REASON
    assert row.back_dated is True
    assert row.business_day.isoformat() == entry["business_day"]
    [audit] = _audit(session, "attendance.review.approve")
    assert audit.entity_id == entry["id"]
    assert audit.created_by == approver.id
    [record_audit] = _audit(session, "attendance.record")
    assert record_audit.created_by == approver.id


def _queue_over_cap(
    client,
    session: Session,
    centre: Centre,
    sevadar: Sevadar,
    submitter: User,
    body: dict,
    recorded_at: datetime | None = None,
) -> dict:
    enable_review_limits(session)
    other = _sevadar(session, centre.id, "Cap filler")
    for _ in range(10):
        _stored_row(session, user=submitter, sevadar=other, centre=centre, recorded_at=recorded_at)
    client.set_user(submitter)
    response = _submit(client, sevadar, {**body, "reason": REASON})
    assert response.status_code == 201, response.text
    return response.json()


def test_approved_entry_label_uses_the_day_it_was_sent(
    authz_client, session: Session, monkeypatch: pytest.MonkeyPatch
):
    centre = _centre(session)
    submitter = _recorder(session, centre.id)
    approver = _approver(session, centre.id)
    sent_same_day = _sevadar(session, centre.id, "Sent same day")
    sent_late = _sevadar(session, centre.id, "Sent late")
    day = _centre_today() - timedelta(days=3)
    sent_at = datetime(day.year, day.month, day.day, 12, tzinfo=MELBOURNE).astimezone(UTC)
    with monkeypatch.context() as frozen:
        frozen.setattr(review_service, "utc_now", lambda: sent_at)
        same_day_entry = _queue_over_cap(
            authz_client, session, centre, sent_same_day, submitter, _past_session(3), sent_at
        )
    late_entry = _queue_over_cap(
        authz_client, session, centre, sent_late, submitter, _past_session(3)
    )
    authz_client.set_user(approver)

    # Both are approved today, 3 days after the session.
    assert _approve(authz_client, _stored_view(session, same_day_entry)).status_code == 200
    assert _approve(authz_client, _stored_view(session, late_entry)).status_code == 200

    [same_day_row] = _attendance_rows(session, sent_same_day)
    [late_row] = _attendance_rows(session, sent_late)
    assert same_day_row.back_dated is False
    assert late_row.back_dated is True
    assert _stored(session, late_entry["id"]).back_dated is False


def _stored_view(session: Session, entry: dict) -> dict:
    stored = _stored(session, entry["id"])
    return {**entry, "row_version": stored.row_version}


def test_reject_writes_nothing_and_keeps_note(authz_client, session: Session):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    entry = _queue(authz_client, session, centre, sevadar, _recorder(session, centre.id))
    approver = _approver(session, centre.id)
    authz_client.set_user(approver)

    response = _reject(authz_client, entry, "  Not seen on the roster.  ")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["status"] == "REJECTED"
    assert payload["decision_note"] == "Not seen on the roster."
    assert payload["decided_by"] == approver.id
    assert payload["attendance_id"] is None
    assert payload["row_version"] == 2
    assert _attendance_rows(session, sevadar) == []
    [audit] = _audit(session, "attendance.review.reject")
    assert audit.entity_id == entry["id"]
    assert audit.reason == "Not seen on the roster."


@pytest.mark.parametrize("note", ["", "abc", "     ", "x" * 501])
def test_reject_note_must_be_5_to_500_characters(authz_client, session: Session, note: str):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    entry = _queue(authz_client, session, centre, sevadar, _recorder(session, centre.id))
    authz_client.set_user(_approver(session, centre.id))

    assert _reject(authz_client, entry, note).status_code == 422
    assert _stored(session, entry["id"]).status == ReviewStatus.PENDING.value


def test_cannot_decide_own_entry(authz_client, session: Session):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    user = _operator(
        session, centre.id, {"attendance.manual", "attendance.approve", "attendance.read"}, "both"
    )
    entry = _queue(authz_client, session, centre, sevadar, _recorder(session, centre.id))
    stored = _stored(session, entry["id"])
    stored.requested_by = user.id
    session.add(stored)
    session.commit()
    authz_client.set_user(user)

    for response in (_approve(authz_client, entry), _reject(authz_client, entry)):
        assert response.status_code == 403, response.text
        assert response.json()["detail"] == (
            "Decide this entry cannot be completed because you sent it yourself. "
            "Ask another approver to decide it."
        )
    assert _stored(session, entry["id"]).status == ReviewStatus.PENDING.value
    assert _attendance_rows(session, sevadar) == []


def test_stale_row_version_returns_409_and_writes_once(authz_client, session: Session):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    entry = _queue(authz_client, session, centre, sevadar, _recorder(session, centre.id))
    authz_client.set_user(_approver(session, centre.id))

    stale = _approve(authz_client, entry, version=99)
    assert stale.status_code == 409, stale.text
    assert "Refresh" in stale.json()["detail"]
    assert _attendance_rows(session, sevadar) == []

    assert _approve(authz_client, entry).status_code == 200
    again = _approve(authz_client, entry)
    assert again.status_code == 409, again.text
    assert len(_attendance_rows(session, sevadar)) == 1
    assert len(_audit(session, "attendance.review.approve")) == 1


@pytest.mark.parametrize(("first", "second"), [("approve", "approve"), ("approve", "reject")])
def test_second_approver_gets_already_actioned_message(
    authz_client, session: Session, first: str, second: str
):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    entry = _queue(authz_client, session, centre, sevadar, _recorder(session, centre.id))
    approver_a = _approver(session, centre.id, "alice")
    approver_b = _approver(session, centre.id, "bob")
    authz_client.set_user(approver_a)
    assert _approve(authz_client, entry).status_code == 200
    authz_client.set_user(approver_b)

    response = (
        _approve(authz_client, entry) if second == "approve" else _reject(authz_client, entry)
    )

    assert response.status_code == 409, response.text
    verb = "Approve" if second == "approve" else "Reject"
    day = display_date(_centre_today())
    assert response.json()["detail"] == (
        f"{verb} cannot be completed because this entry was already approved by "
        f"Alice Approver on {day}. Refresh the list to see entries still waiting."
    )
    assert len(_attendance_rows(session, sevadar)) == 1


def test_already_rejected_message_names_rejecter(authz_client, session: Session):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    entry = _queue(authz_client, session, centre, sevadar, _recorder(session, centre.id))
    authz_client.set_user(_approver(session, centre.id, "alice"))
    assert _reject(authz_client, entry).status_code == 200
    authz_client.set_user(_approver(session, centre.id, "bob"))

    response = _approve(authz_client, entry)

    assert response.status_code == 409
    assert "was already rejected by Alice Approver on" in response.json()["detail"]


def test_approve_refuses_when_sevadar_inactive_or_overlap(authz_client, session: Session):
    centre = _centre(session)
    inactive = _sevadar(session, centre.id, "Inactive")
    overlap = _sevadar(session, centre.id, "Overlap")
    submitter = _recorder(session, centre.id)
    approver = _approver(session, centre.id)
    first = _queue(authz_client, session, centre, inactive, submitter)
    second = _queue(authz_client, session, centre, overlap, submitter)
    inactive.status = SevadarStatus.ON_BREAK
    session.add(inactive)
    open_row = _stored_row(session, user=submitter, sevadar=overlap, centre=centre)
    open_row.end_time = None
    open_row.event_end_time = None
    open_row.business_day = _centre_today() - timedelta(days=15)
    session.add(open_row)
    session.commit()
    authz_client.set_user(approver)

    for entry in (first, second):
        response = _approve(authz_client, entry)
        assert response.status_code == 409, response.text
        detail = response.json()["detail"]
        assert detail.startswith("Approve cannot be completed because ")
        assert "eject this entry" in detail
        if entry is second:
            day = display_date(_centre_today() - timedelta(days=15))
            assert f"already has an open check-in on {day}" in detail
            assert "Close that session first, or reject this entry." in detail
        assert _stored(session, entry["id"]).status == ReviewStatus.PENDING.value
        assert _stored(session, entry["id"]).row_version == 1

    assert _attendance_rows(session, inactive) == []
    assert len(_attendance_rows(session, overlap)) == 1
    assert _audit(session, "attendance.review.approve") == []


def test_approver_without_centre_permission_cannot_decide(authz_client, session: Session):
    centre = _centre(session)
    other = _centre(session, "OTH")
    sevadar = _sevadar(session, centre.id)
    entry = _queue(authz_client, session, centre, sevadar, _recorder(session, centre.id))
    authz_client.set_user(_approver(session, other.id))

    assert _approve(authz_client, entry).status_code == 403
    assert _reject(authz_client, entry).status_code == 403


def test_waiting_list_scoped_to_approver_centres(authz_client, session: Session):
    centre = _centre(session)
    other = _centre(session, "OTH")
    mine = _queue(
        authz_client, session, centre, _sevadar(session, centre.id), _recorder(session, centre.id)
    )
    _insert_entry(
        session,
        other,
        _sevadar(session, other.id, "Far"),
        _operator(session, other.id, {"attendance.manual"}, "far-recorder"),
    )
    authz_client.set_user(_approver(session, centre.id))

    response = authz_client.get(f"{BASE}?view=waiting")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 1
    assert [item["id"] for item in body["items"]] == [mine["id"]]
    assert authz_client.get(f"{BASE}?view=waiting&centre_id={other.id}").status_code == 403


def test_child_centre_entries_visible_to_parent_approver(authz_client, session: Session):
    parent = _centre(session, "PAR")
    child = Centre(
        name="Child", code="CHD", timezone="Australia/Melbourne", parent_centre_id=parent.id
    )
    session.add(child)
    session.commit()
    session.refresh(child)
    entry = _queue(
        authz_client, session, child, _sevadar(session, child.id), _recorder(session, child.id)
    )
    approver = _approver(session, parent.id)
    authz_client.set_user(approver)

    listed = authz_client.get(f"{BASE}?view=waiting").json()
    assert [item["id"] for item in listed["items"]] == [entry["id"]]
    assert listed["items"][0]["limit_days"] == 10
    assert listed["items"][0]["daily_cap"] == 10
    assert listed["items"][0]["daily_count"] == 0
    assert _approve(authz_client, entry).status_code == 200


def test_waiting_view_needs_approve_and_mine_needs_manual(authz_client, session: Session):
    centre = _centre(session)
    authz_client.set_user(_recorder(session, centre.id))
    assert authz_client.get(f"{BASE}?view=waiting").status_code == 403
    authz_client.set_user(_approver(session, centre.id))
    assert authz_client.get(f"{BASE}?view=mine").status_code == 403


def test_possible_duplicate_flag(authz_client, session: Session):
    centre = _centre(session)
    submitter = _recorder(session, centre.id)
    twin = _sevadar(session, centre.id, "Twin")
    real = _sevadar(session, centre.id, "Real")
    clean = _sevadar(session, centre.id, "Clean")
    first = _queue(authz_client, session, centre, twin, submitter)
    second = _queue(authz_client, session, centre, twin, submitter)
    with_row = _queue(authz_client, session, centre, real, submitter)
    alone = _queue(authz_client, session, centre, clean, submitter)
    row = _stored_row(session, user=submitter, sevadar=real, centre=centre)
    row.business_day = _centre_today() - timedelta(days=15)
    session.add(row)
    session.commit()
    authz_client.set_user(_approver(session, centre.id))

    items = {i["id"]: i for i in authz_client.get(f"{BASE}?view=waiting").json()["items"]}

    assert items[first["id"]]["possible_duplicate"] is True
    assert items[second["id"]]["possible_duplicate"] is True
    assert items[with_row["id"]]["possible_duplicate"] is True
    assert items[alone["id"]]["possible_duplicate"] is False


def test_voided_record_is_not_a_possible_duplicate(authz_client, session: Session):
    centre = _centre(session)
    submitter = _recorder(session, centre.id)
    sevadar = _sevadar(session, centre.id)
    entry = _queue(authz_client, session, centre, sevadar, submitter)
    row = _stored_row(session, user=submitter, sevadar=sevadar, centre=centre)
    row.business_day = _centre_today() - timedelta(days=15)
    row.deleted_at = utc_now()
    row.void_reason = "Entered in error"
    session.add(row)
    session.commit()
    authz_client.set_user(_approver(session, centre.id))

    [item] = authz_client.get(f"{BASE}?view=waiting").json()["items"]

    assert item["id"] == entry["id"]
    assert item["possible_duplicate"] is False


def test_mine_view_shows_only_callers_entries(authz_client, session: Session):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    me = _recorder(session, centre.id)
    other = _operator(session, centre.id, {"attendance.manual"}, "other")
    older = _queue(authz_client, session, centre, sevadar, me, 15)
    newer = _queue(authz_client, session, centre, sevadar, me, 16)
    _queue(authz_client, session, centre, sevadar, other, 17)
    authz_client.set_user(me)

    body = authz_client.get(f"{BASE}?view=mine").json()

    assert body["total"] == 2
    assert [item["id"] for item in body["items"]] == [newer["id"], older["id"]]
    for item in body["items"]:
        assert (item["limit_days"], item["daily_count"], item["daily_cap"]) == (None, None, None)


def test_list_pagination_limits(authz_client, session: Session):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    submitter = _recorder(session, centre.id)
    for days in (15, 16, 17):
        _queue(authz_client, session, centre, sevadar, submitter, days)
    authz_client.set_user(_approver(session, centre.id))

    page = authz_client.get(f"{BASE}?view=waiting&limit=2&offset=2").json()

    assert page["total"] == 3
    assert len(page["items"]) == 1
    assert authz_client.get(f"{BASE}?view=waiting&limit=101").status_code == 422


def test_bulk_approve_reports_per_item_results(authz_client, session: Session):
    centre = _centre(session)
    submitter = _recorder(session, centre.id)
    good = _queue(authz_client, session, centre, _sevadar(session, centre.id, "A"), submitter)
    bad_sevadar = _sevadar(session, centre.id, "B")
    bad = _queue(authz_client, session, centre, bad_sevadar, submitter)
    bad_sevadar.status = SevadarStatus.ON_BREAK
    session.add(bad_sevadar)
    session.commit()
    authz_client.set_user(_approver(session, centre.id))

    response = authz_client.post(
        f"{BASE}/approve",
        json={
            "items": [
                {"id": good["id"], "row_version": 1},
                {"id": bad["id"], "row_version": 1},
                {"id": "missing", "row_version": 1},
            ]
        },
    )

    assert response.status_code == 200, response.text
    results = response.json()["results"]
    assert [r["ok"] for r in results] == [True, False, False]
    assert results[0]["message"] is None
    assert results[1]["message"].startswith("Approve cannot be completed because ")
    assert _stored(session, good["id"]).status == ReviewStatus.APPROVED.value
    assert _stored(session, bad["id"]).status == ReviewStatus.PENDING.value
    assert len(session.exec(select(SevadarAttendance)).all()) == 1


@pytest.mark.parametrize("size", [0, 51])
def test_bulk_approve_rejects_more_than_50(authz_client, session: Session, size: int):
    centre = _centre(session)
    authz_client.set_user(_approver(session, centre.id))
    items = [{"id": f"e{n}", "row_version": 1} for n in range(size)]

    assert authz_client.post(f"{BASE}/approve", json={"items": items}).status_code == 422


def test_count_endpoint(authz_client, session: Session):
    centre = _centre(session)
    submitter = _recorder(session, centre.id)
    sevadar = _sevadar(session, centre.id)
    _queue(authz_client, session, centre, sevadar, submitter, 15)
    _queue(authz_client, session, centre, sevadar, submitter, 16)
    authz_client.set_user(_approver(session, centre.id))
    assert authz_client.get(f"{BASE}/count").json() == {"waiting": 2, "queue_on": True}
    authz_client.set_user(submitter)
    assert authz_client.get(f"{BASE}/count").json() == {"waiting": 0, "queue_on": True}


def test_settings_get_for_approve_not_manual(authz_client, session: Session):
    centre = _centre(session)
    authz_client.set_user(_recorder(session, centre.id))
    assert authz_client.get(SETTINGS).status_code == 403
    authz_client.set_user(_approver(session, centre.id))
    assert authz_client.get(SETTINGS).json() == {
        "max_days_back": 10,
        "max_days_back_enabled": False,
        "max_entries_per_day": 10,
        "max_entries_per_day_enabled": False,
    }
    authz_client.set_user(_operator(session, centre.id, {"sevadar.read"}, "reader"))
    assert authz_client.get(SETTINGS).status_code == 403


def test_settings_get_for_role_manage_without_manual_or_approve(authz_client, session: Session):
    centre = _centre(session)
    authz_client.set_user(_operator(session, centre.id, {"role.manage"}, "role-manager"))
    assert authz_client.get(SETTINGS).status_code == 200
    authz_client.set_user(_system_role_user(session, Role.NATIONAL_ADMIN, None, "national-reader"))
    assert authz_client.get(SETTINGS).status_code == 200


def test_settings_put_requires_national_role_manage_and_audits(authz_client, session: Session):
    centre = _centre(session)
    body = {
        "max_days_back": 5,
        "max_days_back_enabled": True,
        "max_entries_per_day": 20,
        "max_entries_per_day_enabled": False,
    }
    authz_client.set_user(_operator(session, centre.id, {"role.manage"}, "centre-manager"))
    assert authz_client.put(SETTINGS, json=body).status_code == 403
    authz_client.set_user(_recorder(session, centre.id))
    assert authz_client.put(SETTINGS, json=body).status_code == 403
    national = _system_role_user(session, Role.NATIONAL_ADMIN, None, "national")
    authz_client.set_user(national)

    response = authz_client.put(SETTINGS, json=body)

    assert response.status_code == 200, response.text
    assert response.json() == body
    assert authz_client.get(SETTINGS).json() == body
    audits = _audit(session, "attendance.review_settings.update")
    assert {a.field for a in audits} == {
        "max_days_back",
        "max_days_back_enabled",
        "max_entries_per_day",
    }
    assert {a.created_by for a in audits} == {national.id}
    for bad in ({**body, "max_days_back": 101}, {**body, "max_entries_per_day": -1}):
        assert authz_client.put(SETTINGS, json=bad).status_code == 422


def test_entries_carry_display_names_on_waiting_and_mine_views(authz_client, session: Session):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id, "Asha")
    sevadar.card_id = "C-1001"
    session.add(sevadar)
    submitter = _recorder(session, centre.id)
    submitter.first_name = "Sam"
    submitter.last_name = "Sender"
    session.add(submitter)
    session.commit()
    entry = _queue(authz_client, session, centre, sevadar, submitter)
    approver = _approver(session, centre.id)
    expected = {
        "sevadar_name": "Asha Test",
        "card_id": "C-1001",
        "centre_name": centre.name,
        "requested_by_name": "Sam Sender",
        "decided_by_name": None,
    }

    authz_client.set_user(approver)
    [waiting] = authz_client.get(f"{BASE}?view=waiting").json()["items"]
    authz_client.set_user(submitter)
    [mine] = authz_client.get(f"{BASE}?view=mine").json()["items"]
    assert {k: waiting[k] for k in expected} == expected
    assert {k: mine[k] for k in expected} == expected

    authz_client.set_user(approver)
    assert _approve(authz_client, entry).json()["decided_by_name"] == "Approver Approver"
    authz_client.set_user(submitter)
    [decided] = authz_client.get(f"{BASE}?view=mine").json()["items"]
    assert decided["decided_by_name"] == "Approver Approver"


def test_waiting_and_count_exclude_callers_own_entries(authz_client, session: Session):
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    entry = _queue(authz_client, session, centre, sevadar, _recorder(session, centre.id))
    other = _approver(session, centre.id, "other")
    both = _operator(
        session, centre.id, {"attendance.manual", "attendance.approve", "attendance.read"}, "both"
    )
    stored = _stored(session, entry["id"])
    stored.requested_by = both.id
    session.add(stored)
    session.commit()

    authz_client.set_user(both)
    assert authz_client.get(f"{BASE}?view=waiting").json()["total"] == 0
    assert authz_client.get(f"{BASE}/count").json() == {"waiting": 0, "queue_on": True}
    assert authz_client.get(f"{BASE}?view=mine").json()["total"] == 1
    authz_client.set_user(other)
    assert authz_client.get(f"{BASE}?view=waiting").json()["total"] == 1
    assert authz_client.get(f"{BASE}/count").json() == {"waiting": 1, "queue_on": True}


def test_missing_entry_gets_three_part_message(authz_client, session: Session):
    centre = _centre(session)
    authz_client.set_user(_approver(session, centre.id))

    response = authz_client.post(f"{BASE}/missing/approve", json={"row_version": 1})

    assert response.status_code == 404
    assert response.json()["detail"] == (
        "Approve cannot be completed because this entry no longer exists. "
        "Refresh the list to see entries still waiting."
    )


def test_bulk_approve_continues_after_a_save_error(
    authz_client, session: Session, monkeypatch: pytest.MonkeyPatch
):
    centre = _centre(session)
    submitter = _recorder(session, centre.id)
    entries = [
        _queue(authz_client, session, centre, _sevadar(session, centre.id, name), submitter)
        for name in ("One", "Two", "Three")
    ]
    real = review_service.insert_manual_attendance
    failing = _stored(session, entries[1]["id"]).sevadar_id

    def flaky(db, **kwargs):
        if kwargs["sevadar_id"] == failing:
            raise OperationalError("insert", {}, Exception("disk I/O error"))
        return real(db, **kwargs)

    monkeypatch.setattr(review_service, "insert_manual_attendance", flaky)
    authz_client.set_user(_approver(session, centre.id))

    response = authz_client.post(
        f"{BASE}/approve",
        json={"items": [{"id": e["id"], "row_version": 1} for e in entries]},
    )

    assert response.status_code == 200, response.text
    results = response.json()["results"]
    assert [r["ok"] for r in results] == [True, False, True]
    assert results[1]["message"] == review_service.SAVE_FAILED_MESSAGE
    assert results[1]["message"].startswith("Approve cannot be completed because SIMS could not")
    statuses = [_stored(session, e["id"]).status for e in entries]
    assert statuses == ["APPROVED", "PENDING", "APPROVED"]


def _mine(client, submitter: User) -> dict:
    client.set_user(submitter)
    response = client.get(f"{BASE}?view=mine")
    assert response.status_code == 200, response.text
    return response.json()["items"][0]


def _queued_for_comment(authz_client, session: Session) -> tuple[Centre, User, User, dict]:
    centre = _centre(session)
    sevadar = _sevadar(session, centre.id)
    submitter = _recorder(session, centre.id)
    entry = _queue(authz_client, session, centre, sevadar, submitter)
    approver = _approver(session, centre.id)
    authz_client.set_user(approver)
    return centre, submitter, approver, entry


def _decide(client, entry: dict, action: str, **extra):
    return client.post(
        f"{BASE}/{entry['id']}/{action}", json={"row_version": entry["row_version"], **extra}
    )


def test_settings_put_round_trip_with_switches(authz_client, session: Session):
    national = _system_role_user(session, Role.NATIONAL_ADMIN, None, "national")
    authz_client.set_user(national)
    body = {
        "max_days_back": 5,
        "max_days_back_enabled": True,
        "max_entries_per_day": 20,
        "max_entries_per_day_enabled": False,
    }

    assert authz_client.put(SETTINGS, json=body).status_code == 200
    assert authz_client.get(SETTINGS).json() == body
    fields = {
        a.field: (a.old_value, a.new_value)
        for a in _audit(session, "attendance.review_settings.update")
    }
    assert fields["max_days_back_enabled"] == ("False", "True")
    assert fields["max_days_back"] == ("10", "5")
    assert "max_entries_per_day_enabled" not in fields
    for missing in body:
        partial = {key: value for key, value in body.items() if key != missing}
        assert authz_client.put(SETTINGS, json=partial).status_code == 422


def test_count_reports_queue_on(authz_client, session: Session):
    centre = _centre(session)
    authz_client.set_user(_recorder(session, centre.id))
    assert authz_client.get(f"{BASE}/count").json() == {"waiting": 0, "queue_on": False}
    enable_review_limits(session)
    assert authz_client.get(f"{BASE}/count").json() == {"waiting": 0, "queue_on": True}


@pytest.mark.parametrize("action", ["approve", "reject"])
@pytest.mark.parametrize("share", [False, True])
def test_comment_visibility_follows_share_flag(authz_client, session: Session, action, share):
    _centre_row, submitter, _approver_user, entry = _queued_for_comment(authz_client, session)
    note = "Checked with desk"

    response = _decide(authz_client, entry, action, note=note, share_note=share)

    assert response.status_code == 200, response.text
    assert response.json()["decision_note"] == note
    assert response.json()["decision_note_shared"] is share
    seen = _mine(authz_client, submitter)
    assert seen["decision_note"] == (note if share else None)
    audits = _audit(session, f"attendance.review.{action}")
    assert [a.reason for a in audits] == [note]
    assert _stored(session, entry["id"]).decision_note == note


def test_approve_comment_hidden_by_default(authz_client, session: Session):
    _centre_row, submitter, _approver_user, entry = _queued_for_comment(authz_client, session)

    response = _decide(authz_client, entry, "approve", note="Checked with desk")

    assert response.json()["decision_note"] == "Checked with desk"
    assert _mine(authz_client, submitter)["decision_note"] is None


def test_manual_submit_response_hides_unshared_note(authz_client, session: Session):
    centre = _centre(session)
    enable_review_limits(session)
    sevadar = _sevadar(session, centre.id)
    submitter = _recorder(session, centre.id)
    authz_client.set_user(submitter)

    response = _submit(authz_client, sevadar, {**_past_session(15), "reason": REASON})

    assert response.status_code == 201, response.text
    assert response.json()["decision_note"] is None
    assert response.json()["decision_note_shared"] is False


@pytest.mark.parametrize("note", [None, "", "   "])
def test_share_without_comment_rejected(authz_client, session: Session, note):
    _centre_row, _submitter, _approver_user, entry = _queued_for_comment(authz_client, session)

    response = _decide(authz_client, entry, "approve", note=note, share_note=True)

    assert response.status_code == 422
    assert _stored(session, entry["id"]).status == ReviewStatus.PENDING.value


@pytest.mark.parametrize("note", ["abc", "x" * 501])
def test_approve_comment_must_be_5_to_500_characters(authz_client, session: Session, note):
    _centre_row, _submitter, _approver_user, entry = _queued_for_comment(authz_client, session)

    assert _decide(authz_client, entry, "approve", note=note).status_code == 422


def test_approve_without_comment_stores_none(authz_client, session: Session):
    _centre_row, _submitter, _approver_user, entry = _queued_for_comment(authz_client, session)

    assert _decide(authz_client, entry, "approve", note="  ").status_code == 200
    stored = _stored(session, entry["id"])
    assert (stored.decision_note, stored.decision_note_shared) == (None, False)


def test_bulk_approve_takes_no_comment(authz_client, session: Session):
    _centre_row, _submitter, _approver_user, entry = _queued_for_comment(authz_client, session)

    response = authz_client.post(
        f"{BASE}/approve",
        json={"items": [{"id": entry["id"], "row_version": entry["row_version"]}]},
    )

    assert response.status_code == 200, response.text
    assert _stored(session, entry["id"]).decision_note is None


def test_approve_with_limits_off_still_decides(authz_client, session: Session):
    _centre_row, _submitter, _approver_user, entry = _queued_for_comment(authz_client, session)
    for key in review_service.SETTING_KEYS:
        if key.endswith("_enabled"):
            row = session.exec(select(SystemSetting).where(SystemSetting.key == key)).one()
            row.value_int = 0
            session.add(row)
    session.commit()
    sevadar_id = _stored(session, entry["id"]).sevadar_id

    response = _decide(authz_client, entry, "approve")

    assert response.status_code == 200, response.text
    assert [row.id for row in _attendance_rows(session, session.get(Sevadar, sevadar_id))]
    assert authz_client.get(f"{BASE}/count").json()["queue_on"] is False


@pytest.mark.parametrize(("shared", "expected"), [(False, None), (True, "x")])
def test_submitter_view_drops_only_unshared_note(shared: bool, expected: str | None):
    now = datetime(2026, 11, 1, tzinfo=UTC)
    payload = AttendanceReviewEntryRead(
        id="e1",
        centre_id="c1",
        sevadar_id="s1",
        start_time=now,
        event_time=now,
        business_day=now.date(),
        days_back=15,
        limit_days=10,
        back_dated=True,
        over_daily_cap=False,
        daily_count=3,
        daily_cap=10,
        route=ReviewRoute.QUEUED,
        status=ReviewStatus.REJECTED,
        requested_by="u1",
        requested_at=now,
        decision_note="x",
        decision_note_shared=shared,
        row_version=2,
    )

    view = review_service.submitter_view(payload)

    assert view.decision_note == expected
    assert (view.limit_days, view.daily_count, view.daily_cap) == (None, None, None)
