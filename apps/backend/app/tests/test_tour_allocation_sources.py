"""Cross-centre allocation pools and the manual guest identity boundary."""

from datetime import timedelta

import pytest
from sqlalchemy import func
from sqlmodel import select

from app.core.config import settings
from app.core.time import utc_now
from app.models.audit_log import AuditLog
from app.models.base import new_uuid
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import SangatStatus
from app.models.sevadar import SevadarStatus
from app.models.tour_eoi import TourEoiSubmission
from app.services.tour_allocation_candidates import candidates, host_centre
from app.tests.tour_eoi_support import (
    API,
    make_centre,
    make_sevadar,
    run_lock_held_elsewhere,
    user_with,
)

pytestmark = pytest.mark.unit
SOURCES = {
    "melbourne": "MEL",
    "adelaide": "ADL",
    "tasmania": "HBA",
    "darwin": "DRW",
    "sydney": "SYD",
    "perth": "PER",
    "sydney-regional": "SYD",
    "brisbane": "BNE",
    "canberra": "CAN",
    "new-location": "NEW",
}


@pytest.fixture
def centres(session, monkeypatch):
    monkeypatch.setattr(settings, "TOUR_EOI_INCLUDE_GUESTS", True)
    monkeypatch.setattr(
        settings, "TOUR_EOI_LOCATION_CENTRES", ",".join(f"{s}:{c}" for s, c in SOURCES.items())
    )
    return {
        code: make_centre(session, code, code.title()) for code in set(SOURCES.values()) | {"LST"}
    }


def _mirror(db, centre, source, person=None, **overrides):
    now = utc_now()
    values = dict(
        remote_id=new_uuid(),
        form_id=new_uuid(),
        centre_id=centre.id,
        location_slug=source,
        sevadar_id=person.id if person else None,
        external_reference_id=str(person.simsv1_sevadar_id) if person else "",
        match_status="MATCHED" if person else "NOT_FOUND",
        initials="T.P.",
        availability="yes",
        remote_submitted_at=now,
        remote_updated_at=now,
    )
    row = TourEoiSubmission(**(values | overrides))
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _person(db, centre, **flags):
    return make_sevadar(
        db, centre, 1234, "Test", "Person", **({"status": SevadarStatus.ACTIVE} | flags)
    )


def test_disjoint_pools_include_statewide_tas_and_future_sydney_sources(session, centres):
    expected = {"melbourne": set(), "sydney": set(), "perth": set()}
    for source, code in SOURCES.items():
        person = _person(session, centres["LST"] if source == "tasmania" else centres[code])
        _mirror(
            session,
            centres[code],
            source,
            person,
            availability="partial",
            unavailable_dates=["Friday"],
        )
        dest = (
            "melbourne"
            if source in {"melbourne", "adelaide", "tasmania", "darwin"}
            else "perth"
            if source == "perth"
            else "sydney"
        )
        expected[dest].add(person.id)
    for dest in expected:
        pool = candidates(session, dest)
        assert {p.sevadar_id for p in pool} == expected[dest]
        assert all(p.availability == "partial" and p.unavailable_dates == ["Friday"] for p in pool)
    assert len(set.union(*expected.values())) == len(SOURCES)
    assert host_centre(session, "melbourne").id == centres["MEL"].id
    assert host_centre(session, "sydney").id == centres["SYD"].id
    assert host_centre(session, "perth").id == centres["PER"].id


def test_wrong_centre_stale_duplicate_unavailable_or_not_verified_never_allocatable(
    session, centres
):
    mel, syd = centres["MEL"], centres["SYD"]
    for changes in [
        {"availability": "no"},
        {"availability": None},
        {"access_active": False},
        {"match_status": "CHECK_INITIALS"},
        {"match_status": "AMBIGUOUS"},
        {"location_slug": None},
        {"location_slug": "historical-unconfigured"},
        {"location_slug": "sydney"},
        {"snapshot_present": False},
    ]:
        _mirror(session, mel, "melbourne", _person(session, mel), **changes)
    _mirror(
        session, mel, "melbourne", _person(session, syd)
    )  # same legacy number, wrong SIMS identity
    _mirror(session, mel, "melbourne", _person(session, mel, status=SevadarStatus.BLOCKED))
    _mirror(session, mel, "melbourne", _person(session, mel, sangat_status=SangatStatus.INACTIVE))
    revised = _person(session, mel)
    t = utc_now()
    _mirror(session, mel, "melbourne", revised, remote_submitted_at=t - timedelta(days=2))
    _mirror(
        session,
        mel,
        "melbourne",
        revised,
        availability="no",
        remote_submitted_at=t - timedelta(days=1),
    )
    _mirror(session, mel, "melbourne", guest_name="Test Person", identity_mode="guest")
    eligible = _person(session, mel)
    original = _mirror(session, mel, "melbourne", eligible)
    assert [(p.sevadar_id, p.submission_id) for p in candidates(session, "melbourne")] == [
        (eligible.id, original.id)
    ]
    assert not candidates(session, "sydney")
    assert not candidates(session, "melbourne", sevadar_id=revised.id)


@pytest.fixture
def guest_case(session, authz_client, centres):
    user = user_with(session, "planner@example.test", (Role.NATIONAL_ADMIN, None))
    authz_client.set_user(user)
    row = _mirror(
        session, centres["HBA"], "tasmania", guest_name="Test Person", identity_mode="guest"
    )
    person = _person(session, centres["LST"])
    outsider = _person(session, centres["PER"])
    return row, person, outsider, user


def test_guest_review_explicit_scoped_audited_and_reversible(session, authz_client, guest_case):
    row, person, outsider, user = guest_case
    base = f"{API}/tour-eoi/allocation/melbourne/guests"
    list_response = authz_client.get(base)
    assert list_response.status_code == 200, list_response.text
    (guest,) = list_response.json()["items"]
    assert guest["guest_name"] == "Test Person" and guest["sevadar_id"] is None
    item_url = f"{base}/{row.id}"
    assert authz_client.get(item_url + "/people?search=Test%20Person").json() == [
        {
            "sevadar_id": person.id,
            "display_name": "Test Person",
            "source_centre_name": "Lst",
            "legacy_sevadar_id": 1234,
        }
    ]
    assert authz_client.get(item_url + "/people?search=%25%25").json() == []
    assert (
        authz_client.get(
            item_url.replace("/melbourne/", "/sydney/") + "/people?search=1234"
        ).status_code
        == 404
    )

    def match(target, revision):
        return authz_client.put(
            item_url + "/match", json={"sevadar_id": target, "revision": revision}
        )

    assert match(outsider.id, guest["revision"]).status_code == 422
    assert not candidates(session, "melbourne")
    with run_lock_held_elsewhere():
        assert match(person.id, guest["revision"]).status_code == 409
    confirmed = match(person.id, guest["revision"])
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["sevadar_id"] == person.id
    assert match(None, guest["revision"]).status_code == 409
    assert authz_client.get(base + "?status=matched").json()["total"] == 1
    assert authz_client.get(base).json()["total"] == 0
    assert [p.sevadar_id for p in candidates(session, "melbourne")] == [person.id]
    conflict = _mirror(
        session,
        session.get(Centre, row.centre_id),
        "tasmania",
        guest_name="Another",
        identity_mode="guest",
    )
    (other,) = authz_client.get(base).json()["items"]
    assert (
        authz_client.put(
            f"{base}/{conflict.id}/match",
            json={"sevadar_id": person.id, "revision": other["revision"]},
        ).status_code
        == 409
    )
    undone = match(None, confirmed.json()["revision"])
    assert undone.status_code == 200 and undone.json()["sevadar_id"] is None
    assert not candidates(session, "melbourne")
    assert match(person.id, guest["revision"]).status_code == 409  # ABA token not reusable
    audits = session.exec(
        select(AuditLog)
        .where(AuditLog.action == "tour_eoi.guest_review")
        .order_by(AuditLog.created_at)
    ).all()
    assert [(a.old_value, a.new_value, a.created_by) for a in audits] == [
        (None, person.id, user.id),
        (person.id, None, user.id),
    ]


def test_sydney_regional_guest_can_be_linked_to_regional_home_not_another_state(
    session, authz_client, centres, guest_case
):
    _row, _tas, perth, _user = guest_case
    regional = _person(session, make_centre(session, "BER", "Berry"))
    guest = _mirror(
        session, centres["SYD"], "sydney-regional", guest_name="Test Person", identity_mode="guest"
    )
    base = f"{API}/tour-eoi/allocation/sydney/guests"
    (pending,) = authz_client.get(base).json()["items"]
    assert pending["source_location"] == "sydney-regional"
    url = f"{base}/{guest.id}"
    assert [p["sevadar_id"] for p in authz_client.get(url + "/people?search=1234").json()] == [
        regional.id
    ]
    for target, expected in [(perth.id, 422), (regional.id, 200)]:
        assert (
            authz_client.put(
                url + "/match", json={"sevadar_id": target, "revision": pending["revision"]}
            ).status_code
            == expected
        )
    assert [p.sevadar_id for p in candidates(session, "sydney")] == [regional.id]
    assert not candidates(session, "melbourne")
    assert not candidates(session, "perth")


def test_review_queue_rejects_foreign_verified_or_stale_rows_and_non_admins(
    session, authz_client, centres, guest_case
):
    row, person, _, _ = guest_case
    base = f"{API}/tour-eoi/allocation/melbourne/guests"
    for flags in [
        {"snapshot_present": False},
        {"identity_mode": "verified"},
        {"access_active": False},
    ]:
        hidden = _mirror(
            session, centres["HBA"], "tasmania", **({"identity_mode": "guest"} | flags)
        )
        assert authz_client.get(f"{base}/{hidden.id}/people?search=Test").status_code == 404
    assert authz_client.get(base).json()["total"] == 1
    authz_client.set_user(
        user_with(session, "coord@example.test", (Role.CENTRE_ADMIN, centres["HBA"].id))
    )
    assert authz_client.get(base).status_code == 403
    assert authz_client.get(f"{base}/{row.id}/people?search=Test").status_code == 403
    assert (
        authz_client.put(
            f"{base}/{row.id}/match", json={"sevadar_id": person.id, "revision": "0" * 64}
        ).status_code
        == 403
    )
    assert (
        session.exec(
            select(func.count())
            .select_from(AuditLog)
            .where(AuditLog.action == "tour_eoi.guest_review")
        ).one()
        == 0
    )


def test_disabling_guest_feed_immediately_revokes_review_and_allocation(
    monkeypatch, session, authz_client, guest_case
):
    guest, person, _, _ = guest_case
    base = f"{API}/tour-eoi/allocation/melbourne/guests"
    (pending,) = authz_client.get(base).json()["items"]
    url = f"{base}/{guest.id}/match"
    confirmed = authz_client.put(
        url, json={"sevadar_id": person.id, "revision": pending["revision"]}
    )
    assert confirmed.status_code == 200
    monkeypatch.setattr(settings, "TOUR_EOI_INCLUDE_GUESTS", False)
    assert authz_client.get(base).json()["total"] == 0
    assert (
        authz_client.put(
            url, json={"sevadar_id": None, "revision": confirmed.json()["revision"]}
        ).status_code
        == 404
    )
    assert not candidates(session, "melbourne")
