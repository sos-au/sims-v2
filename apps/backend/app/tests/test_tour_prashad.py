"""Prashad admissions are per person and session, not per seva area."""

import pytest
from sqlmodel import select

from app.models.attendance import SevadarAttendance
from app.models.family import Family, FamilySangat
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.seva_area import SevaArea
from app.models.seva_demand import SevaDemand
from app.models.sevadar import Sevadar
from app.models.tour_allocation import TourAllocation
from app.models.tour_eoi import TourEoiSubmission
from app.models.tour_prashad import PrashadRegistration
from app.tests.test_tour_allocation import _input, data  # noqa: F401
from app.tests.tour_eoi_support import API, user_with

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


@pytest.fixture
def tour(data, authz_client, session):  # noqa: F811
    for submission, target in [(data.mel_eoi, data.a), (data.mel_eoi, data.b), (data.adl, data.a)]:
        assert authz_client.post(data.url, json=_input(submission, target)).status_code == 204
    child = session.get(Sevadar, session.get(TourEoiSubmission, data.mel_eoi).sevadar_id)
    child.birth_year = 2013
    family = Family(centre_id=data.mel, suburb="Test")
    other = Sangat(centre_id=data.mel, first_name="Test", last_name="Other")
    session.add_all([family, other, child])
    session.flush()
    session.add_all(
        [
            FamilySangat(family_id=family.id, sangat_id=s, relationship=rel)
            for s, rel in [(child.sangat_id, "Child"), (other.id, "Child")]
        ]
    )
    session.commit()
    data.child = "s:" + child.id
    data.relative = "p:" + other.id
    data.base = f"{API}/tour-prashad/melbourne/{data.event}"
    return data


def create(client, tour, mode="sevadars_only"):
    result = client.post(tour.base, json={"mode": mode, "name": "Lunch", "day": "2027-04-10"})
    assert result.status_code == 201, result.text
    return tour.base + "/" + result.json()["id"]


def test_only_mode_eligible_child_multiple_areas_and_access(tour, authz_client, session):
    c = authz_client
    url = create(c, tour)
    people = c.get(url).json()["people"]
    assert len(people) == 2
    assert len(next(p for p in people if p["key"] == tour.child)["areas"]) == 2
    assert c.get(url + "/sevadars", params={"q": "120"}).status_code == 403
    for extra in [
        {"sevadars": [{"sevadar_id": tour.adl_sevadar, "relationship": "Child"}]},
        {"guests": [{"name": "Sam", "relationship": "Child"}]},
    ]:
        assert c.post(url + "/register", json={"sponsor": tour.child, **extra}).status_code == 422
    assert c.post(url + "/register", json={"sponsor": tour.relative}).status_code == 409
    assert c.post(url + "/register", json={"sponsor": tour.child}).status_code == 204
    assert c.get(url.replace(tour.event, tour.syd_event)).status_code == 404
    c.set_user(user_with(session, "viewer@example.test", (Role.VIEWER, tour.mel)))
    assert c.get(url).status_code == 403
    assert c.post(url + "/register", json={"sponsor": tour.child}).status_code == 403


def test_reporting_uses_event_year_and_only_readable_profiles(tour, authz_client, session):
    c = authz_client
    url = create(c, tour, "sevadars_and_family")
    profile = session.get(Sevadar, tour.child[2:])
    session.get(Sangat, profile.sangat_id).gender = GenderEnum.FEMALE
    session.commit()
    body = {"sponsor": tour.child, "guests": [{"name": "Demo Guest", "relationship": "Other"}]}
    assert c.post(url + "/register", json=body).status_code == 204
    people = c.get(url).json()["people"]
    child = next(p for p in people if p["key"] == tour.child)
    assert (child["age"], child["gender"], child["source_centre"]) == (14, "F", "Melbourne")
    guest = next(p for p in people if p["sponsor"])
    assert guest["age"] is None and guest["gender"] is None
    c.set_user(user_with(session, "reports@example.test", (Role.TOUR_COORDINATOR, tour.mel)))
    rows = c.get(url).json()["people"]
    assert rows and all(p["age"] is None and p["gender"] is None for p in rows)


def test_report_definitions_shared_with_event_planners_only(tour, authz_client, session):
    c = authz_client
    url = create(c, tour)
    dinner = c.post(
        tour.base, json={"name": "Dinner", "mode": "sevadars_and_family", "day": "2027-04-10"}
    )
    other = tour.base + "/" + dinner.json()["id"]
    settings = dict(
        group="area",
        split="age",
        population="Registered",
        area="",
        kind="",
        gender="",
        age="",
        centre="",
    )
    body = dict(name="Area by age", settings=settings)
    assert (
        c.post(
            url + "/reports", json={**body, "settings": {**settings, "people": ["name"]}}
        ).status_code
        == 422
    )
    assert (
        c.post(
            url + "/reports", json={**body, "settings": {**settings, "split": "area"}}
        ).status_code
        == 422
    )
    created = c.post(url + "/reports", json=body)
    assert created.status_code == 200, created.text
    report = created.json()
    assert report["settings"] == settings
    assert c.post(url + "/reports", json=body).status_code == 409
    assert (
        c.post(
            url + "/reports", json={"name": "Gender", "settings": {**settings, "group": "gender"}}
        ).status_code
        == 200
    )
    c.set_user(user_with(session, "second@example.test", (Role.TOUR_COORDINATOR, tour.mel)))
    reports = c.get(url).json()["reports"]
    assert len(reports) == 2 and report in reports
    assert c.get(other).json()["reports"] == []
    assert c.post(other + "/reports", json=report).status_code == 404
    assert c.delete(other + "/reports/" + report["id"], params={"version": 1}).status_code == 404
    update = c.post(url + "/reports", json={**report, "name": "Updated"})
    assert update.json()["version"] == 2
    assert c.post(url + "/reports", json=report).status_code == 409
    path = url + "/reports/" + report["id"]
    assert c.delete(path, params={"version": 1}).status_code == 409
    assert c.delete(path, params={"version": 2}).status_code == 204
    assert len(c.get(url).json()["reports"]) == 1
    c.set_user(user_with(session, "no-reports@example.test", (Role.VIEWER, tour.mel)))
    assert c.get(url).status_code == 403
    assert c.post(url + "/reports", json=body).status_code == 403
    assert c.delete(path, params={"version": 2}).status_code == 403


def test_sevadar_family_link_preserves_pass_and_attendance(tour, authz_client, session):
    c = authz_client
    url = create(c, tour, "sevadars_and_family")
    sponsor = "s:" + tour.adl_sevadar
    for key in [sponsor, tour.child]:
        assert c.post(url + "/register", json={"sponsor": key}).status_code == 204
    rows = c.get(url).json()["people"]
    child = next(p for p in rows if p["key"] == tour.child)
    rid = child["registration_id"]
    action = {"registration_id": rid, "version": 1, "action": "check_in"}
    assert c.post(url + "/action", json=action).status_code == 204
    passes = {"registration_ids": [rid]}
    before = c.post(url + "/passes", json=passes).json()
    assert before[0]["kind"] == "Sevadar"
    by_id = c.get(url + "/sevadars", params={"q": "#120"}).json()
    assert {p["centre"] for p in by_id} == {"Melbourne", "Sydney", "Adelaide"}
    matches = c.get(url + "/sevadars", params={"q": "test  mel"}).json()
    assert len(matches) == 1 and matches[0]["registered"]
    link = {"sevadar_id": matches[0]["sevadar_id"], "relationship": "Child"}
    body = {"sponsor": sponsor, "sevadars": [link]}
    for _ in range(2):
        assert c.post(url + "/register", json=body).status_code == 204
    rows = c.get(url).json()["people"]
    assert len(rows) == 2
    linked = next(p for p in rows if p["key"] == tour.child)
    assert linked["sponsor"] == sponsor and linked["relationship"] == "Child"
    assert linked["areas"] == child["areas"] and linked["checked_in_at"]
    assert linked["registration_id"] == rid and linked["version"] == 3
    assert c.post(url + "/passes", json=passes).json() == before
    assert len(session.exec(select(FamilySangat)).all()) == 2
    assert (
        c.post(url + "/action", json={**action, "version": 3, "action": "unlink"}).status_code
        == 204
    )
    assert all(not p["sponsor"] for p in c.get(url).json()["people"])
    assert c.post(url + "/passes", json=passes).json() == before


def test_sevadar_links_are_scoped_and_cannot_duplicate_or_move_people(tour, authz_client, session):
    c = authz_client
    url = create(c, tour, "sevadars_and_family")
    sid = session.get(TourEoiSubmission, tour.syd).sevadar_id
    link = {"sevadar_id": sid, "relationship": "Spouse"}
    body = {"sponsor": tour.child, "sevadars": [link]}
    for links, expected in [
        ([link, link], 409),
        ([{**link, "sevadar_id": tour.child[2:]}], 409),
        ([{**link, "sevadar_id": "unknown"}], 422),
    ]:
        assert c.post(url + "/register", json={**body, "sevadars": links}).status_code == expected
    assert not any(p["registration_id"] for p in c.get(url).json()["people"])
    assert c.post(url + "/register", json=body).status_code == 204
    other = {**body, "sponsor": "s:" + tour.adl_sevadar}
    assert c.post(url + "/register", json=other).status_code == 409
    rows = c.get(url).json()["people"]
    assert len(rows) == 3 and sum(bool(p["registration_id"]) for p in rows) == 2
    member = next(p for p in rows if p["key"] == "s:" + sid)
    assert member["sponsor"] == tour.child and not member["areas"] and not member["review"]
    c.set_user(user_with(session, "tour.only@example.test", (Role.TOUR_COORDINATOR, tour.mel)))
    assert c.get(url + "/sevadars", params={"q": "120"}).status_code == 403
    assert c.post(url + "/register", json=body).status_code == 403


def test_family_mode_uses_manual_guests_even_if_the_name_is_in_sangat(tour, authz_client, session):
    c = authz_client
    url = create(c, tour, "sevadars_and_family")
    assert c.get(url + "/household", params={"sponsor": tour.child}).status_code == 404
    old_request = {"sponsor": tour.child, "members": [tour.relative]}
    assert c.post(url + "/register", json=old_request).status_code == 422
    assert not any(p["registration_id"] for p in c.get(url).json()["people"])
    request = {"sponsor": tour.child}
    manual = {**request, "guests": [{"name": "Test Other", "relationship": "Other"}]}
    assert c.post(url + "/register", json=manual).status_code == 204
    member = next(p for p in c.get(url).json()["people"] if p["name"] == "Test Other")
    assert member["key"].startswith("g:") and member["relationship"] == "Other"
    assert c.post(url + "/register", json=manual).status_code == 409
    guest = {**request, "guests": [{"name": "Alex Test", "relationship": "Spouse"}]}
    assert c.post(url + "/register", json=guest).status_code == 204
    assert c.post(url + "/register", json=guest).status_code == 409
    people = c.get(url).json()["people"]
    assert sum(bool(p["registration_id"]) for p in people) == 3
    assert len(session.exec(select(FamilySangat)).all()) == 2
    sponsor = next(p for p in people if p["key"] == tour.child)
    assert (
        c.post(
            url + "/action",
            json={"registration_id": sponsor["registration_id"], "version": 1, "action": "cancel"},
        ).status_code
        == 409
    )


def test_legacy_family_pass_survives_without_a_second_sevadar_registration(
    tour, authz_client, session
):
    c = authz_client
    url = create(c, tour, "sevadars_and_family")
    assert c.post(url + "/register", json={"sponsor": tour.child}).status_code == 204
    existing = PrashadRegistration(
        session_id=url.rsplit("/", 1)[-1],
        person_key=tour.relative,
        sponsor_key=tour.child,
        name="Test Other",
        relationship="Child",
        pass_code="PR-existing",
    )
    profile = Sevadar(sangat_id=tour.relative[2:])
    session.add_all([existing, profile])
    session.commit()
    link = {"sevadar_id": profile.id, "relationship": "Child"}
    body = {"sponsor": tour.child, "sevadars": [link]}
    assert c.post(url + "/register", json=body).status_code == 409
    rows = c.get(url).json()["people"]
    assert sum(bool(p["registration_id"]) for p in rows) == 2
    relative = next(p for p in rows if p["key"] == tour.relative)
    assert relative["sponsor"] == tour.child
    passes = c.post(url + "/passes", json={"registration_ids": [relative["registration_id"]]})
    assert passes.json()[0]["code"] == "PR-existing"


def test_lost_allocations_require_review_for_sevadar_and_family(tour, authz_client, session):
    c = authz_client
    url = create(c, tour, "sevadars_and_family")
    body = {"sponsor": tour.child, "guests": [{"name": "Alex Test", "relationship": "Child"}]}
    assert c.post(url + "/register", json=body).status_code == 204
    for row in session.exec(
        select(TourAllocation).where(TourAllocation.submission_id == tour.mel_eoi)
    ):
        session.delete(row)
    session.commit()
    registered = [p for p in c.get(url).json()["people"] if p["registration_id"]]
    assert len(registered) == 2
    for p in registered:
        assert p["review"]
        body = {"registration_id": p["registration_id"], "version": 1, "action": "check_in"}
        assert c.post(url + "/action", json=body).status_code == 409
        assert (
            c.post(url + "/passes", json={"registration_ids": [p["registration_id"]]}).status_code
            == 409
        )


@pytest.mark.parametrize("mode", ["sevadars_only", "sevadars_and_family"])
def test_area_exclusions_are_per_event_and_rechecked_before_issuing(
    tour, authz_client, session, mode
):
    c = authz_client
    demand = session.get(SevaDemand, tour.a)
    parent = demand.seva_area_id
    sub = SevaArea(
        name="Kitchen inside",
        code="KITCHEN_IN",
        depth=2,
        parent_id=parent,
        parent_centre_id=tour.mel,
        event_type_id=session.get(SevaArea, parent).event_type_id,
    )
    session.add(sub)
    session.flush()
    demand.seva_area_id = sub.id
    session.commit()
    areas = {a["name"]: a for a in c.get(tour.base + "/areas").json()}
    assert areas["Kitchen inside"]["parent_id"] == parent
    body = {"name": "Tea", "day": "2027-04-10", "mode": mode, "excluded_area_ids": ["unrelated"]}
    assert c.post(tour.base, json=body).status_code == 422
    body["excluded_area_ids"] = [parent]
    created = c.post(tour.base, json=body).json()
    url = tour.base + "/" + created["id"]
    people = c.get(url).json()["people"]
    assert [(p["key"], p["areas"]) for p in people] == [(tour.child, ["Parking"])]
    assert c.post(url + "/register", json={"sponsor": "s:" + tour.adl_sevadar}).status_code == 409
    assert c.post(url + "/register", json={"sponsor": tour.child}).status_code == 204
    row = c.get(url).json()["people"][0]
    action = {"registration_id": row["registration_id"], "action": "check_in", "version": 1}
    assert c.post(url + "/action", json=action).status_code == 204
    edit = {"version": 1, "excluded_area_ids": [sub.id, areas["Parking"]["id"]]}
    assert c.put(url + "/exclusions", json=edit).status_code == 200
    assert c.put(url + "/exclusions", json=edit).status_code == 409
    row = c.get(url).json()["people"][0]
    assert row["review"] and row["checked_in_at"]
    action.update(action="distribute", version=2)
    assert c.post(url + "/action", json=action).status_code == 409
    assert len(c.get(create(c, tour)).json()["people"]) == 2
    assert (
        c.put(url + "/exclusions", json={"version": 2, "excluded_area_ids": []}).status_code == 200
    )
    assert c.post(url + "/action", json=action).status_code == 204


def test_pass_and_distribution_are_scoped_and_reversible(tour, authz_client, session):
    c = authz_client
    url = create(c, tour)
    assert c.post(url + "/register", json={"sponsor": tour.child}).status_code == 204
    row = next(p for p in c.get(url).json()["people"] if p["registration_id"])
    assert "pass_code" not in row
    rid = row["registration_id"]

    def action(name, version):
        return c.post(
            url + "/action", json={"registration_id": rid, "version": version, "action": name}
        ).status_code

    def code():
        return c.post(url + "/passes", json={"registration_ids": [rid]}).json()[0]["code"]

    old = code()
    assert c.post(url + "/scan", json={"code": old}).json() == rid
    other = c.post(
        tour.base, json={"name": "Dinner", "day": "2027-04-10", "mode": "sevadars_and_family"}
    ).json()
    assert c.post(tour.base + "/" + other["id"] + "/scan", json={"code": old}).status_code == 404
    assert action("reissue", 1) == 204
    assert c.post(url + "/scan", json={"code": old}).status_code == 404
    assert code() != old
    assert action("distribute", 2) == 409
    assert action("check_in", 2) == 204
    assert action("check_in", 3) == 409
    assert action("distribute", 3) == 204
    assert action("distribute", 3) == 409
    assert action("distribute", 4) == 409
    assert action("undo_check_in", 4) == 409
    assert action("undo_distribution", 4) == 204
    assert action("undo_check_in", 5) == 204
    assert action("cancel", 6) == 204
    assert not session.exec(select(SevadarAttendance)).all()
