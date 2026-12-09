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
from app.models.role_enum import Role, permission_id, role_id
from app.models.sangat import SangatStatus
from app.models.seva import Seva
from app.models.seva_area import MASTER_TOUR_EVENT_TYPE_CODE, Event, EventType, SevaArea
from app.models.seva_demand import SevaDemand
from app.models.sevadar import SevadarStatus
from app.models.tour_allocation import TourAllocationContact, TourEventSevaDay
from app.models.tour_eoi import TourEoiSubmission
from app.models.user import RolePermission
from app.services.tour_allocation_candidates import (
    candidates,
    host_centre,
    matching_home_centre_ids,
)
from app.services.tour_allocation_identity import identity_signature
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
        legacy_sevadar_id=person.simsv1_sevadar_id if person else None,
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


def test_all_hosts_allocate_verified_matches_regardless_of_profile_status(session, centres):
    cases = [
        *((status, SangatStatus.ACTIVE) for status in SevadarStatus),
        *(
            (SevadarStatus.ACTIVE, status)
            for status in SangatStatus
            if status != SangatStatus.ACTIVE
        ),
        (SevadarStatus.PIPELINE, SangatStatus.LEFT_COUNTRY),
    ]
    for host, centre in (
        ("melbourne", centres["MEL"]),
        ("sydney", centres["SYD"]),
        ("perth", centres["PER"]),
    ):
        expected = set()
        for number, (seva_status, person_status) in enumerate(cases, 1000):
            person = make_sevadar(
                session,
                centre,
                number,
                "Test",
                "Person",
                status=seva_status,
                sangat_status=person_status,
            )
            row = _mirror(session, centre, host, person)
            expected.add((row.id, person.id))
        assert {(p.submission_id, p.sevadar_id) for p in candidates(session, host)} == expected


@pytest.mark.parametrize(
    ("host", "source"),
    [("melbourne", "adelaide"), ("sydney", "sydney-regional"), ("perth", "perth")],
)
def test_inactive_confirmed_guest_can_be_planned_and_published_at_each_host(
    session, authz_client, centres, host, source
):
    home = centres[SOURCES[host]]
    profile = _person(session, home, status=SevadarStatus.PIPELINE)
    guest = _mirror(
        session, centres[SOURCES[source]], source, identity_mode="guest", guest_name="Test Person"
    )
    # Use an already confirmed match: status-neutral allocation must not require a new search.
    link = TourAllocationContact(
        submission_id=guest.id,
        identity_hash=identity_signature(guest),
        confirmed_host=host,
        confirmed_sevadar_id=profile.id,
    )
    when = utc_now().date() + timedelta(days=30)
    kind = EventType(code=MASTER_TOUR_EVENT_TYPE_CODE, name="Master Tour")
    event = Event(
        centre_id=home.id, event_type_id=kind.id, name="Tour", start_date=when, end_date=when
    )
    area = SevaArea(
        name="Kitchen", code="KITCHEN", depth=1, parent_centre_id=home.id, event_type_id=kind.id
    )
    target = SevaDemand(event_id=event.id, seva_area_id=area.id, required_count=1)
    session.add_all([link, kind, event, area, target])
    session.commit()
    authz_client.set_user(user_with(session, "planner@example.test", (Role.NATIONAL_ADMIN, None)))
    url = f"{API}/tour-eoi/allocation/{host}/{event.id}"
    saved = authz_client.post(
        url + "/assignments", json={"submission_id": guest.id, "target_id": target.id}
    )
    assert saved.status_code == 204, saved.text
    dates = {"dates": [when.isoformat()]}
    preview = authz_client.post(url + "/event-seva/preview", json=dates)
    assert preview.status_code == 200 and preview.json()["ready_count"] == 1, preview.text
    result = authz_client.post(
        url + "/event-seva/confirm",
        json={**dates, "preview_token": preview.json()["preview_token"]},
    )
    assert result.status_code == 200 and result.json()["created_count"] == 1, result.text
    day = session.exec(select(TourEventSevaDay)).one()
    assert (day.submission_id, day.sevadar_id, day.seva_id) == (guest.id, profile.id, None)
    assert not session.exec(select(Seva.id)).all()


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
        _mirror(
            session,
            mel,
            "melbourne",
            _person(session, mel, status=SevadarStatus.PIPELINE),
            **changes,
        )
    _mirror(
        session, mel, "melbourne", _person(session, syd)
    )  # same legacy number, wrong SIMS identity
    revised = _person(session, mel, sangat_status=SangatStatus.UNREACHABLE_BY_PHONE)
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
    named_guest = _mirror(
        session, mel, "melbourne", guest_name="Test Person", identity_mode="guest"
    )
    eligible = _person(session, mel)
    original = _mirror(session, mel, "melbourne", eligible)
    assert {(p.sevadar_id, p.submission_id) for p in candidates(session, "melbourne")} == {
        (eligible.id, original.id),
        (None, named_guest.id),
    }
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
    detail = authz_client.get(item_url)
    assert detail.status_code == 200 and detail.json() == guest
    assert authz_client.get(item_url.replace("/melbourne/", "/sydney/")).status_code == 404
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
    assert [(c.submission_id, c.sevadar_id) for c in candidates(session, "melbourne")] == [
        (row.id, None)
    ]
    with run_lock_held_elsewhere():
        assert match(person.id, guest["revision"]).status_code == 409
    confirmed = match(person.id, detail.json()["revision"])
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["sevadar_id"] == person.id
    assert authz_client.get(item_url).json() == confirmed.json()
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
    assert {c.submission_id for c in candidates(session, "melbourne") if c.sevadar_id is None} == {
        row.id,
        conflict.id,
    }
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
    assert [p.submission_id for p in candidates(session, "melbourne")] == [_row.id]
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
        assert authz_client.get(f"{base}/{hidden.id}").status_code == 404
        assert authz_client.get(f"{base}/{hidden.id}/people?search=Test").status_code == 404
    assert authz_client.get(base).json()["total"] == 1
    authz_client.set_user(
        user_with(session, "coord@example.test", (Role.CENTRE_ADMIN, centres["HBA"].id))
    )
    assert authz_client.get(base).status_code == 403
    assert authz_client.get(f"{base}/{row.id}").status_code == 403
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


def test_guest_detail_excludes_host_only_planners_and_contact_confirmed_guests(
    session, authz_client, centres, guest_case
):
    guest, person, _, planner = guest_case
    url = f"{API}/tour-eoi/allocation/melbourne/guests/{guest.id}"
    coordinator = user_with(
        session, "host@example.test", (Role.TOUR_COORDINATOR, centres["MEL"].id)
    )
    authz_client.set_user(coordinator)
    assert authz_client.get(url).status_code == 403

    authz_client.set_user(planner)
    session.add(
        TourAllocationContact(
            submission_id=guest.id,
            identity_hash=identity_signature(guest),
            confirmed_host="melbourne",
            confirmed_sevadar_id=person.id,
        )
    )
    session.commit()
    assert authz_client.get(url).status_code == 404


def test_guest_search_and_confirmation_require_current_read_at_the_sims_home_centre(
    session, centres, authz_client, guest_case
):
    guest, source_person, _, _ = guest_case
    host_person = _person(session, centres["MEL"])
    url = f"{API}/tour-eoi/allocation/melbourne/guests/{guest.id}"
    people = url + "/people?search=1234"
    revision = authz_client.get(url).json()["revision"]
    assert {p["sevadar_id"] for p in authz_client.get(people).json()} == {
        source_person.id,
        host_person.id,
    }
    linked_guest = _mirror(
        session, centres["HBA"], "tasmania", identity_mode="guest", guest_name="Already Reviewed"
    )
    linked_url = f"{API}/tour-eoi/allocation/melbourne/guests/{linked_guest.id}"
    linked = authz_client.put(
        linked_url + "/match",
        json={
            "sevadar_id": host_person.id,
            "revision": authz_client.get(linked_url).json()["revision"],
        },
    )
    assert linked.status_code == 200, linked.text
    # The planner keeps national tour management but now only has profile
    # read permission at the guest's actual source home (Launceston).
    grant = session.exec(
        select(RolePermission).where(
            RolePermission.role_id == role_id(Role.NATIONAL_ADMIN),
            RolePermission.permission_id == permission_id("sevadar.read"),
        )
    ).one()
    session.delete(grant)
    session.commit()
    authz_client.set_user(
        user_with(
            session,
            "source-reader@example.test",
            (Role.NATIONAL_ADMIN, None),
            (Role.CENTRE_ADMIN, centres["LST"].id),
        )
    )
    assert [p["sevadar_id"] for p in authz_client.get(people).json()] == [source_person.id]
    denied = authz_client.put(
        url + "/match", json={"sevadar_id": host_person.id, "revision": revision}
    )
    assert denied.status_code in {403, 422}
    assert authz_client.get(url).json()["sevadar_id"] is None
    # A hidden profile is not an unmatched guest. No overwriting the existing
    # link, even with a fresh revision and a different, readable target.
    protected = authz_client.get(linked_url).json()
    assert protected["is_linked"] is True
    assert protected["sevadar_id"] is None and protected["display_name"] is None
    for target in (source_person.id, None):
        denied = authz_client.put(
            linked_url + "/match", json={"sevadar_id": target, "revision": protected["revision"]}
        )
        assert denied.status_code == 403
    session.refresh(linked_guest)
    assert linked_guest.sevadar_id == host_person.id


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
    assert authz_client.get(f"{base}/{guest.id}").status_code == 404
    assert (
        authz_client.put(
            url, json={"sevadar_id": None, "revision": confirmed.json()["revision"]}
        ).status_code
        == 404
    )
    assert not candidates(session, "melbourne")


def test_eoi_only_participants_distinguish_source_and_submissions_without_inventing_sims_person(
    session, centres
):
    def verified(source, number, **flags):
        return _mirror(
            session,
            centres[SOURCES[source]],
            source,
            **(
                {
                    "external_reference_id": str(number),
                    "legacy_sevadar_id": number,
                    "initials": "A.D.",
                }
                | flags
            ),
        )

    a = verified("adelaide", 304, availability="partial", unavailable_dates=["Friday"])
    b = verified("brisbane", 304)
    # The shared numeric identifier belongs to a different jurisdiction; do not attach it.
    make_sevadar(session, centres["PER"], 304, "Other", "Person")
    for local in ("melbourne", "sydney", "perth"):
        verified(local, 304)
    guests = [
        _mirror(session, centres["HBA"], "tasmania", identity_mode="guest", guest_name="Same Name")
        for _ in range(2)
    ]
    for flags in [
        {"access_active": False},
        {"availability": None},
        {"availability": "no"},
        {"snapshot_present": False},
        {"guest_name": " "},
        {"match_status": "AMBIGUOUS"},
    ]:
        _mirror(
            session,
            centres["HBA"],
            "tasmania",
            **({"identity_mode": "guest", "guest_name": "Hidden"} | flags),
        )
    pool = candidates(session, "melbourne")
    assert {c.submission_id for c in pool} == {a.id, *(g.id for g in guests)}
    assert all(c.sevadar_id is None for c in pool)
    ext = next(c for c in pool if c.identity_mode == "verified")
    assert (
        ext.display_name,
        ext.external_reference_id,
        ext.source_centre_name,
        ext.unavailable_dates,
    ) == ("A.D.", "304", "Adl", ["Friday"])
    assert (
        len([p for p in pool if p.identity_mode == "guest" and p.display_name == "Same Name"]) == 2
    )
    assert [c.submission_id for c in candidates(session, "sydney")] == [b.id]
    assert not candidates(session, "perth")
    assert not candidates(session, "sydney", submission_id=a.id)


def test_unlinked_verified_latest_per_source_ref_and_never_bypasses_match_uncertainty(
    session, centres
):
    adelaide = centres["ADL"]

    def verified(number, **flags):
        return _mirror(
            session,
            adelaide,
            "adelaide",
            **(
                {
                    "legacy_sevadar_id": number,
                    "external_reference_id": str(number),
                    "initials": "A.B.",
                }
                | flags
            ),
        )

    for number, flags in enumerate(
        [
            {"availability": "no"},
            {"access_active": False},
            {"match_status": "CHECK_INITIALS"},
            {"match_status": "AMBIGUOUS"},
            {"match_status": "INVALID_REFERENCE"},
            {"external_reference_id": "not-an-id"},
            {"initials": ""},
            {"initials": "..."},
            {"external_reference_id": "1111"},
        ],
        100,
    ):
        older = verified(number)
        verified(number, **flags)
        assert not candidates(session, "melbourne", submission_id=older.id)
    # A disconnected sync row must not stand in for a local inactive/blocked person.
    for number, status in [(501, SevadarStatus.ACTIVE), (502, SevadarStatus.BLOCKED)]:
        verified(number)
        make_sevadar(session, adelaide, number, "Local", "Sevadar", status=status)
    # Rank by canonical number, not its printed padding.
    verified(503)
    current = verified(503, external_reference_id="00503")
    verified(504, external_reference_id="000503")
    assert [p.submission_id for p in candidates(session, "melbourne")] == [current.id]


def test_host_storage_does_not_infer_host_identity_but_guests_can_search_the_host(
    session, authz_client, monkeypatch
):
    monkeypatch.setattr(settings, "TOUR_EOI_INCLUDE_GUESTS", True)
    monkeypatch.setattr(
        settings,
        "TOUR_EOI_LOCATION_CENTRES",
        "melbourne:MEL,adelaide:MEL,tasmania:MEL,darwin:MEL",
    )
    host = make_centre(session, "MEL", "Melbourne")
    local = _person(session, host)
    valid = {
        slug: _mirror(session, host, slug, external_reference_id="1234", legacy_sevadar_id=1234)
        for slug in ("adelaide", "tasmania", "darwin")
    }
    guest = _mirror(session, host, "adelaide", identity_mode="guest", guest_name="Test Person")
    # Even an obsolete MATCHED row must not expose the host-local names/identities.
    _mirror(session, host, "darwin", local, external_reference_id="5432", legacy_sevadar_id=5432)
    expected = {r.id: s.title() for s, r in valid.items()} | {guest.id: "Adelaide"}
    pool = candidates(session, "melbourne")
    assert {c.submission_id: c.source_centre_name for c in pool} == expected
    assert all(c.sevadar_id is None for c in pool)
    assert matching_home_centre_ids(session, "melbourne", host.id) == {host.id}
    assert all(not matching_home_centre_ids(session, slug, host.id) for slug in valid)
    authz_client.set_user(
        user_with(session, "host-planner@test.invalid", (Role.NATIONAL_ADMIN, None))
    )
    base = f"{API}/tour-eoi/allocation/melbourne/guests"
    (pending,) = authz_client.get(base).json()["items"]
    assert pending["source_centre_name"] == "Adelaide"
    assert [
        p["sevadar_id"] for p in authz_client.get(f"{base}/{guest.id}/people?search=1234").json()
    ] == [local.id]
    assert authz_client.get(f"{base}/{guest.id}").json()["sevadar_id"] is None

    old_link = _mirror(
        session, host, "adelaide", local, identity_mode="guest", guest_name="EOI applicant"
    )
    (old,) = authz_client.get(base + "?status=matched").json()["items"]
    assert old["display_name"] is None and old["guest_name"] == "EOI applicant"
    assert not candidates(session, "melbourne", submission_id=old_link.id)
    assert (
        authz_client.put(
            f"{base}/{old_link.id}/match", json={"sevadar_id": None, "revision": old["revision"]}
        ).status_code
        == 200
    )

    # A real home centre, if it becomes available, is distinct from the storage centre.
    adl = make_centre(session, "ADL", "Adelaide")
    hobart = make_centre(session, "HBA", "Hobart")
    darwin = make_centre(session, "DRW", "Darwin")
    adl_person = _person(session, adl)
    for slug, home in [("adelaide", adl), ("tasmania", hobart), ("darwin", darwin)]:
        assert matching_home_centre_ids(session, slug, host.id) == {home.id}
    assert {
        p["sevadar_id"] for p in authz_client.get(f"{base}/{guest.id}/people?search=1234").json()
    } == {adl_person.id, local.id}
    # A new local record means verified Adelaide needs (re)sync for true matching.
    assert valid["adelaide"].id not in {c.submission_id for c in candidates(session, "melbourne")}


def test_future_hosted_source_does_not_infer_sydney_home_but_regional_keeps_its_explicit_policy(
    session, monkeypatch
):
    monkeypatch.setattr(
        settings, "TOUR_EOI_LOCATION_CENTRES", "sydney:SYD,sydney-regional:SYD,future-centre:SYD"
    )
    monkeypatch.setattr(settings, "TOUR_EOI_INCLUDE_GUESTS", True)
    host = make_centre(session, "SYD", "Sydney")
    berry = make_centre(session, "BER", "Berry")
    assert matching_home_centre_ids(session, "sydney-regional", host.id) == {host.id, berry.id}
    assert not matching_home_centre_ids(session, "future-centre", host.id)
    a = _mirror(session, host, "sydney-regional", identity_mode="guest", guest_name="A")
    b = _mirror(session, host, "future-centre", identity_mode="guest", guest_name="B")
    assert {
        c.submission_id: (c.source_location_slug, c.source_centre_name)
        for c in candidates(session, "sydney")
    } == {
        a.id: ("sydney-regional", "Sydney Regional"),
        b.id: ("future-centre", "Future Centre"),
    }
