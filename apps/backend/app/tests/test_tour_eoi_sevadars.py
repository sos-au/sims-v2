"""The combined tour EOI list (GET /tour-eoi/sevadars): every active sevadar of
the EOI centre with their EOI, plus EOIs not linked to one; EOI / search /
attendance / seva / last-tour / gender / age / answer filters, counts, sorting
and scope privacy."""

from __future__ import annotations

from copy import deepcopy
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlmodel import Session

from app.core.time import centre_today, utc_now
from app.models.attendance import SevadarAttendance
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat, SangatStatus
from app.models.seva import Seva, SevaRole, SevaStatus
from app.models.seva_area import MASTER_TOUR_EVENT_TYPE_CODE, Event, EventType, SevaArea
from app.models.sevadar import Sevadar, SevadarStatus
from app.services import tour_eoi_sync
from app.tests.tour_eoi_support import (
    API,
    configure,
    item,
    make_centre,
    make_sevadar,
    payload,
    route_fetch_through,
    transport_for,
    user_with,
)

pytestmark = pytest.mark.unit

LIST = f"{API}/tour-eoi/sevadars"
COVERAGE = f"{API}/tour-eoi/coverage"
FORM = "10000000-0000-0000-0000-000000000003"
Q_OVERALL = "q-overall"
Q_SAT = "q-sat"
Q_QA = "q-qa-listen"
Q_COMMENT = "q-comment"
Q_SEVA = "q-seva"
Q_RETIRED = "q-retired"
ACTIVE = SevadarStatus.ACTIVE


def _question(qid, prompt, qtype, position, *, options=(), active=True):
    return {
        "id": qid,
        "form_id": FORM,
        "prompt": prompt,
        "question_type": qtype,
        "options": list(options),
        "position": position,
        "active": active,
    }


QUESTIONS = [
    _question(Q_OVERALL, "I am available on the specified dates for Seva.", "yes_no", 1),
    _question(Q_SAT, "Are you available on Saturday, 27 March 2027?", "yes_no", 2),
    _question(Q_COMMENT, "Comments", "long_text", 3),
    _question(
        Q_QA, "I understand that I may not have the opportunity to listen to Q&A.", "yes_no", 4
    ),
    _question(Q_SEVA, "Preferred seva", "multi_select", 5, options=["Parking", "Kitchen"]),
    _question(Q_RETIRED, "Old question", "short_text", 0, active=False),
]


def answered(n, ref, initials, answers=None, **kw):
    row = item(n, ref, initials, **kw)
    if answers is not None:
        row["answers"] = [{"question_id": k, "value": v} for k, v in answers.items()]
    return row


def feed(items, questions=QUESTIONS):
    body = payload(items)
    if questions is not None:
        body["questions"] = deepcopy(questions)
    return body


def sync(session: Session, body: dict):
    run = tour_eoi_sync.run_sync(session, trigger="SCHEDULED", fetch=transport_for(body))
    assert run is not None and run.status == "SUCCEEDED", run and run.error
    run.started_at = run.finished_at = utc_now() - timedelta(minutes=5)
    session.add(run)
    session.commit()
    return run


@pytest.fixture(autouse=True)
def _configured(monkeypatch):
    configure(monkeypatch)
    route_fetch_through(monkeypatch, transport_for(feed([])))


@pytest.fixture
def centres(session):
    return make_centre(session, "MEL", "Melbourne"), make_centre(session, "SYD", "Sydney")


@pytest.fixture
def people(session, centres):
    """MEL active: Asha 101 (EOI), Bina 202 (no EOI), Chetan 303 (EOI, initials off);
    MEL closed Dev 404 (EOI); SYD active Sydney 505 (EOI); unknown ID 999 (EOI)."""
    mel, syd = centres
    sevadars = {
        "asha": make_sevadar(session, mel, 101, "Asha", "Rao", status=ACTIVE),
        "bina": make_sevadar(session, mel, 202, "Bina", "Singh", status=ACTIVE),
        "chetan": make_sevadar(session, mel, 303, "Chetan", "Das", status=ACTIVE),
        "dev": make_sevadar(session, mel, 404, "Dev", "Old", status=SevadarStatus.CLOSED),
        "syd": make_sevadar(session, syd, 505, "Sydney", "Person", status=ACTIVE),
    }
    sync(
        session,
        feed(
            [
                answered(
                    1,
                    "101",
                    "A.R.",
                    {
                        Q_SEVA: ["Parking", "Kitchen"],
                        Q_QA: True,
                        Q_OVERALL: True,
                        Q_SAT: True,
                        "q-unknown": "kept, listed last",
                    },
                    submitted_at="2026-09-10T00:00:00Z",
                ),
                answered(
                    2,
                    "303",
                    "X.Y.",
                    {Q_QA: False, Q_SAT: False, Q_COMMENT: "Friday only"},
                    availability="partial",
                    submitted_at="2026-09-12T00:00:00Z",
                ),
                answered(3, "404", "D.O.", {Q_OVERALL: True}, submitted_at="2026-09-11T00:00:00Z"),
                answered(4, "505", "S.P.", {Q_QA: True}, submitted_at="2026-09-13T00:00:00Z"),
                # An older-format item without answers.
                answered(5, "999", "N.F.", None, submitted_at="2026-09-09T00:00:00Z"),
            ]
        ),
    )
    return sevadars


def _national(session, client):
    client.set_user(user_with(session, "nat@sims.org.au", (Role.NATIONAL_ADMIN, None)))


def _keys(body):
    return [
        (row["display_name"], (row["submission"] or {}).get("initials")) for row in body["items"]
    ]


def _today(session: Session, centre: Centre) -> date:
    return centre_today(session, centre.id)


# ---------------------------------------------------------------------------
# Rows, counts and the EOI filter
# ---------------------------------------------------------------------------


def test_rows_counts_and_eoi_filter(authz_client, session, people, centres):
    mel, _ = centres
    _national(session, authz_client)

    body = authz_client.get(LIST).json()
    assert body["centre"] == {"id": mel.id, "name": "Melbourne"}
    assert body["attendance_day"] == "all"
    assert body["counts"] == {"all": 6, "submitted": 5, "not_submitted": 1}
    assert body["total"] == 6
    # Name order; rows without a SIMS name (unknown ID) last.
    assert _keys(body) == [
        ("Asha Rao", "A.R."),
        ("Bina Singh", None),
        ("Chetan Das", "X.Y."),
        ("Dev Old", "D.O."),
        ("Sydney Person", "S.P."),
        (None, "N.F."),
    ]
    rows = {row["legacy_sevadar_id"]: row for row in body["items"]}
    assert rows[101]["eligible"] is True and rows[101]["key"] == rows[101]["sevadar_id"]
    assert rows[101]["sevadar_status"] == "Active"
    # Linked by SIMS v1 ID even though the initials need checking.
    assert rows[303]["eligible"] is True
    assert rows[303]["submission"]["match_status"] == "CHECK_INITIALS"
    assert rows[202]["submission"] is None
    # EOIs from people who are not active sevadars of the centre still get a row.
    assert (rows[404]["eligible"], rows[404]["sevadar_status"]) == (False, "Closed")
    assert rows[404]["key"].startswith("eoi:")
    assert (rows[999]["eligible"], rows[999]["sevadar_id"]) == (False, None)
    assert rows[999]["submission"]["answers"] is None

    # Answers in form order; answers to unknown questions last.
    assert rows[101]["submission"]["answers"] == [
        {"question_id": Q_OVERALL, "value": True},
        {"question_id": Q_SAT, "value": True},
        {"question_id": Q_QA, "value": True},
        {"question_id": Q_SEVA, "value": ["Parking", "Kitchen"]},
        {"question_id": "q-unknown", "value": "kept, listed last"},
    ]
    assert [q["id"] for q in body["questions"]] == [
        Q_RETIRED,
        Q_OVERALL,
        Q_SAT,
        Q_COMMENT,
        Q_QA,
        Q_SEVA,
    ]
    assert body["questions"][-1] == {
        "id": Q_SEVA,
        "prompt": "Preferred seva",
        "question_type": "multi_select",
        "options": ["Parking", "Kitchen"],
        "position": 5,
        "active": True,
    }
    # Timestamps keep their microseconds and carry an explicit Z.
    assert rows[101]["submission"]["remote_submitted_at"] == "2026-09-10T00:00:00Z"
    assert body["status"]["last_success_at"].endswith("Z")

    submitted = authz_client.get(LIST, params={"eoi": "submitted"}).json()
    assert submitted["total"] == 5
    assert submitted["counts"] == body["counts"]  # counts ignore the eoi filter
    missing = authz_client.get(LIST, params={"eoi": "not_submitted"}).json()
    assert [row["display_name"] for row in missing["items"]] == ["Bina Singh"]

    newest = authz_client.get(LIST, params={"sort": "submitted"}).json()
    assert [row["legacy_sevadar_id"] for row in newest["items"]] == [505, 303, 404, 101, 999, 202]

    page = authz_client.get(LIST, params={"offset": 4, "limit": 4}).json()
    assert page["total"] == 6 and len(page["items"]) == 2

    for bad in ({"eoi": "maybe"}, {"limit": 201}, {"sort": "age"}, {"match_status": "matched"}):
        assert authz_client.get(LIST, params=bad).status_code == 422, bad


def test_eligibility_requires_active_person_and_sevadar(authz_client, session, centres):
    mel, _ = centres
    make_sevadar(session, mel, 11, "Active", "Person", status=ACTIVE)
    make_sevadar(session, mel, 12, "Pipeline", "Person")
    make_sevadar(session, mel, 13, "On", "Break", status=SevadarStatus.ON_BREAK)
    # Moved interstate but still an Active sevadar: not eligible.
    make_sevadar(
        session,
        mel,
        14,
        "Moved",
        "Away",
        status=ACTIVE,
        sangat_status=SangatStatus.MOVED_INTERSTATE,
    )
    sync(session, feed([item(1, "14", "MA")]))
    _national(session, authz_client)

    body = authz_client.get(LIST).json()
    rows = {row["legacy_sevadar_id"]: row for row in body["items"]}
    assert set(rows) == {11, 14}
    assert rows[11]["eligible"] is True
    # The moved person's EOI still shows, as a non-eligible row.
    assert (rows[14]["eligible"], rows[14]["display_name"]) == (False, "Moved Away")


def test_search_match_and_availability_filters(authz_client, session, people):
    _national(session, authz_client)

    def names(**params):
        return [
            row["display_name"] for row in authz_client.get(LIST, params=params).json()["items"]
        ]

    assert names(search="chetan") == ["Chetan Das"]
    assert names(search="x.y") == ["Chetan Das"]  # EOI initials
    assert names(search="202") == ["Bina Singh"]  # SIMS v1 ID
    assert names(search="%") == []  # no wildcard semantics
    assert names(match_status="CHECK_INITIALS") == ["Chetan Das"]
    # Availability filters never match people without an EOI.
    assert names(availability="partial") == ["Chetan Das"]
    assert "Bina Singh" not in names(availability="yes")
    assert names(availability="unknown") == []


def test_out_of_scope_rows_hide_sims_details(authz_client, session, people, centres):
    mel, _ = centres
    authz_client.set_user(user_with(session, "mel@sims.org.au", (Role.CENTRE_ADMIN, mel.id)))

    body = authz_client.get(LIST).json()
    rows = {row["legacy_sevadar_id"]: row for row in body["items"]}
    hidden = rows[505]
    assert hidden["display_name"] is None and hidden["sevadar_id"] is None
    assert hidden["attendance_12m"] is None and hidden["existing_seva"] is None
    assert hidden["sevadar_status"] is None and hidden["last_tour_seva"] is None
    assert hidden["submission"]["initials"] == "S.P."
    assert authz_client.get(LIST, params={"search": "sydney"}).json()["total"] == 0
    # Filters on SIMS details never match hidden people.
    ids = {
        row["legacy_sevadar_id"]
        for row in authz_client.get(LIST, params={"attendance_max": 5}).json()["items"]
    }
    assert 505 not in ids and 999 not in ids and 101 in ids
    assert 505 not in {
        row["legacy_sevadar_id"]
        for row in authz_client.get(LIST, params={"last_tour": "none"}).json()["items"]
    }

    authz_client.set_user(user_with(session, "nat2@sims.org.au", (Role.NATIONAL_ADMIN, None)))
    rows = {row["legacy_sevadar_id"]: row for row in authz_client.get(LIST).json()["items"]}
    assert rows[505]["display_name"] == "Sydney Person"
    assert authz_client.get(LIST, params={"search": "sydney person"}).json()["total"] == 1


# ---------------------------------------------------------------------------
# Attendance
# ---------------------------------------------------------------------------


def _attend(session, sevadar, centre, days_ago_list, *, deleted=False):
    today = _today(session, centre)
    for days_ago in days_ago_list:
        session.add(
            SevadarAttendance(
                sevadar_id=sevadar.id,
                centre_id=centre.id,
                business_day=today - timedelta(days=days_ago),
                start_time=utc_now() - timedelta(days=days_ago),
                deleted_at=utc_now() if deleted else None,
            )
        )
    session.commit()


def test_attendance_range_filters_and_sort(authz_client, session, people, centres):
    mel, _ = centres
    _attend(session, people["asha"], mel, [1, 2, 3, 400])
    _attend(session, people["bina"], mel, [5])
    _attend(session, people["bina"], mel, [6], deleted=True)
    _national(session, authz_client)

    def names(**params):
        return [
            row["display_name"] for row in authz_client.get(LIST, params=params).json()["items"]
        ]

    assert names(attendance_min=2) == ["Asha Rao"]
    assert names(attendance_min=1, attendance_max=1) == ["Bina Singh"]
    # 0..0 includes visible people with no check-ins, never unknown ones.
    assert names(attendance_max=0) == ["Chetan Das", "Dev Old", "Sydney Person"]
    body = authz_client.get(LIST, params={"sort": "attendance"}).json()
    assert [row["attendance_12m"] for row in body["items"]] == [3, 1, 0, 0, 0, None]
    assert body["items"][0]["display_name"] == "Asha Rao"
    assert authz_client.get(LIST, params={"attendance_min": -1}).status_code == 422
    assert authz_client.get(LIST, params={"attendance_max": 1001}).status_code == 422


def test_attendance_counts_distinct_days_by_weekday(authz_client, session, people, centres):
    mel, _ = centres
    today = _today(session, mel)
    last_sunday = today - timedelta(days=(today.weekday() + 1) % 7)
    asha = people["asha"]
    for day, deleted in [
        (last_sunday, False),
        (last_sunday, False),  # a second check-in on the same day is one day
        (last_sunday - timedelta(days=7), False),  # Sunday
        (last_sunday - timedelta(days=1), False),  # Saturday
        (last_sunday - timedelta(days=371), False),  # beyond 12 months
        (last_sunday - timedelta(days=14), True),  # deleted
    ]:
        session.add(
            SevadarAttendance(
                sevadar_id=asha.id,
                centre_id=mel.id,
                business_day=day,
                start_time=datetime.combine(day, datetime.min.time(), tzinfo=UTC),
                deleted_at=utc_now() if deleted else None,
            )
        )
    session.commit()
    _national(session, authz_client)

    def attendance(**params):
        body = authz_client.get(LIST, params=params).json()
        rows = {row["legacy_sevadar_id"]: row for row in body["items"]}
        return body["attendance_day"], rows[101]["attendance_12m"]

    assert attendance() == ("all", 3)
    assert attendance(attendance_day="sunday") == ("sunday", 2)
    assert attendance(attendance_day="saturday") == ("saturday", 1)
    assert authz_client.get(LIST, params={"attendance_day": "monday"}).status_code == 422


# ---------------------------------------------------------------------------
# Current seva
# ---------------------------------------------------------------------------


def _area(session, event_type, centre, name, code, *, parent=None, depth=0):
    area = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event_type.id,
        parent_id=parent.id if parent is not None else None,
        name=name,
        code=code,
        depth=depth,
    )
    session.add(area)
    session.commit()
    session.refresh(area)
    return area


def _event_type(session, code, name):
    event_type = EventType(code=code, name=name)
    session.add(event_type)
    session.commit()
    session.refresh(event_type)
    return event_type


def _event(session, centre, event_type, name, **kw):
    event = Event(centre_id=centre.id, event_type_id=event_type.id, name=name, **kw)
    session.add(event)
    session.commit()
    session.refresh(event)
    return event


def test_existing_seva_excludes_pool_register_and_inactive(authz_client, session, people, centres):
    mel, _ = centres
    asha = people["asha"]
    regular = _event_type(session, "EOI-REG", "EOI regular seva")
    event = _event(session, mel, regular, "Regular Satsang")
    facilities = _area(session, regular, mel, "Facilities", "EOI-FAC")
    pool = _area(session, regular, mel, "Pool", "EOI-POOL")
    transport = _area(
        session, regular, mel, "Transport", "EOI-TRANSPORT", parent=facilities, depth=1
    )
    register = _area(
        session, regular, mel, "Attendance Register", "EOI-REG-AREA", parent=facilities, depth=1
    )
    pool_general = _area(session, regular, mel, "General", "EOI-POOL-GEN", parent=pool, depth=1)
    driver = _area(session, regular, mel, "Driver", "EOI-DRIVER", parent=transport, depth=2)
    table = _area(session, regular, mel, "Table A", "EOI-TABLE", parent=register, depth=2)
    today = _today(session, mel)
    session.add_all(
        [
            Seva(
                sevadar_id=asha.id,
                event_id=event.id,
                seva_area_id=driver.id,
                role=SevaRole.HEAD_SEVADAR,
            ),
            # Duplicate path + role is listed once.
            Seva(
                sevadar_id=asha.id,
                event_id=event.id,
                seva_area_id=driver.id,
                role=SevaRole.HEAD_SEVADAR,
            ),
            Seva(sevadar_id=asha.id, event_id=event.id, seva_area_id=pool_general.id),
            Seva(sevadar_id=asha.id, event_id=event.id, seva_area_id=table.id),
            Seva(
                sevadar_id=asha.id,
                event_id=event.id,
                seva_area_id=transport.id,
                status=SevaStatus.INACTIVE,
            ),
            Seva(
                sevadar_id=asha.id,
                event_id=event.id,
                seva_area_id=transport.id,
                end_date=today - timedelta(days=1),
            ),
            Seva(
                sevadar_id=asha.id,
                event_id=event.id,
                seva_area_id=transport.id,
                deleted_at=utc_now(),
            ),
        ]
    )
    session.commit()
    _national(session, authz_client)

    rows = {row["legacy_sevadar_id"]: row for row in authz_client.get(LIST).json()["items"]}
    assert rows[101]["existing_seva"] == [
        {
            "category": "Facilities",
            "area": "Transport",
            "sub_area": "Driver",
            "role": "HEAD_SEVADAR",
        }
    ]
    assert rows[202]["existing_seva"] == []
    assert rows[999]["existing_seva"] is None


def _coverage_taxonomy(session, centre):
    event_type = _event_type(session, "EOI-COVERAGE", "EOI coverage")
    event = _event(session, centre, event_type, "Regular seva")
    satsang = _area(session, event_type, centre, "Satsang", "EOI-COV-SATSANG")
    property_category = _area(session, event_type, centre, "Property", "EOI-COV-PROPERTY")
    areas = {
        "audio": _area(
            session, event_type, centre, "Audio Visual", "EOI-COV-AV", parent=satsang, depth=1
        ),
        "kitchen": _area(
            session, event_type, centre, "Kitchen", "EOI-COV-KITCHEN", parent=satsang, depth=1
        ),
        "register": _area(
            session,
            event_type,
            centre,
            "Attendance Register",
            "EOI-COV-REGISTER",
            parent=satsang,
            depth=1,
        ),
        "cleaning": _area(
            session,
            event_type,
            centre,
            "Cleaning",
            "EOI-COV-CLEANING",
            parent=property_category,
            depth=1,
        ),
    }
    areas["sound"] = _area(
        session, event_type, centre, "Sound desk", "EOI-COV-SOUND", parent=areas["audio"], depth=2
    )
    return event, areas


def test_seva_filters_and_satsang_area_coverage(authz_client, session, centres):
    mel, _ = centres
    submitted = make_sevadar(session, mel, 101, "Already", "Submitted", status=ACTIVE)
    missing_audio = make_sevadar(session, mel, 202, "Audio", "Missing", status=ACTIVE)
    missing_kitchen = make_sevadar(session, mel, 303, "Kitchen", "Missing", status=ACTIVE)
    missing_property = make_sevadar(session, mel, 404, "Property", "Missing", status=ACTIVE)
    # Moved interstate but still an Active sevadar: excluded from coverage and lists.
    moved_kitchen = make_sevadar(
        session,
        mel,
        505,
        "Moved",
        "Kitchen",
        status=ACTIVE,
        sangat_status=SangatStatus.MOVED_INTERSTATE,
    )
    event, areas = _coverage_taxonomy(session, mel)

    def seva(sevadar, area):
        return Seva(sevadar_id=sevadar.id, event_id=event.id, seva_area_id=areas[area].id)

    session.add_all(
        [
            # Two assignments under Audio Visual must still count this person once.
            seva(submitted, "audio"),
            seva(submitted, "sound"),
            seva(missing_audio, "sound"),
            seva(missing_kitchen, "kitchen"),
            seva(moved_kitchen, "kitchen"),
            seva(missing_property, "cleaning"),
            # Excluded from filters and the breakdown.
            seva(missing_property, "register"),
        ]
    )
    session.commit()
    sync(session, feed([item(1, "101", "AS")]))
    authz_client.set_user(user_with(session, "coverage@sims.org.au", (Role.VIEWER, mel.id)))

    body = authz_client.get(COVERAGE).json()
    assert body["centre"] == {"id": mel.id, "name": "Melbourne"}
    assert body["status"]["last_run"]["status"] == "SUCCEEDED"
    assert body["categories"] == ["Satsang", "Property"]
    assert body["areas"] == [
        {"category": "Property", "area": "Cleaning"},
        {"category": "Satsang", "area": "Audio Visual"},
        {"category": "Satsang", "area": "Kitchen"},
    ]
    assert body["satsang_areas"] == [
        {"area": "Audio Visual", "total": 2, "submitted": 1, "missing": 1},
        {"area": "Kitchen", "total": 1, "submitted": 0, "missing": 1},
    ]

    def legacy(**params):
        return [
            row["legacy_sevadar_id"]
            for row in authz_client.get(LIST, params=params).json()["items"]
        ]

    audio = {"seva_category": "Satsang", "seva_area": "Audio Visual"}
    assert legacy(**audio) == [101, 202]
    assert legacy(eoi="submitted", **audio) == [101]
    assert legacy(eoi="not_submitted", **audio) == [202]
    assert legacy(eoi="not_submitted", seva_category="Satsang") == [202, 303]
    assert legacy(eoi="not_submitted", seva_category="Property", seva_area="Cleaning") == [404]
    assert legacy(seva_area="Attendance Register") == []
    assert authz_client.get(LIST, params={"seva_category": "Spiritual"}).status_code == 422


def test_seva_filter_does_not_reveal_out_of_scope_sevadars(authz_client, session, centres):
    mel, syd = centres
    # A Sydney sevadar who filled in the Melbourne form: their seva is hidden from
    # Melbourne-scoped users, so the area filter must not reveal it either.
    sydney = make_sevadar(session, syd, 777, "Syd", "Person", status=ACTIVE)
    event_type = _event_type(session, "EOI-SCOPE", "EOI scope")
    event = _event(session, syd, event_type, "Regular")
    root = _area(session, event_type, syd, "Satsang", "EOI-SCOPE-ROOT")
    parking = _area(session, event_type, syd, "Parking", "EOI-SCOPE-0", parent=root, depth=1)
    session.add(Seva(sevadar_id=sydney.id, event_id=event.id, seva_area_id=parking.id))
    session.commit()
    sync(session, feed([item(1, "777", "SP")]))
    params = {"seva_category": "Satsang", "seva_area": "Parking"}

    authz_client.set_user(user_with(session, "mel@sims.org.au", (Role.VIEWER, mel.id)))
    assert authz_client.get(LIST).json()["total"] == 1
    assert authz_client.get(LIST, params=params).json()["total"] == 0

    authz_client.set_user(user_with(session, "nat2@sims.org.au", (Role.NATIONAL_ADMIN, None)))
    assert authz_client.get(LIST, params=params).json()["total"] == 1


def test_coverage_and_filters_agree_on_area_name_variants(authz_client, session, centres):
    mel, _ = centres
    first = make_sevadar(session, mel, 801, "First", "Person", status=ACTIVE)
    second = make_sevadar(session, mel, 802, "Second", "Person", status=ACTIVE)
    event_type = _event_type(session, "EOI-NAMES", "EOI names")
    event = _event(session, mel, event_type, "Regular")
    root = _area(session, event_type, mel, "Satsang", "EOI-NAMES-ROOT")
    # Same area entered twice with different case/spacing: one logical area.
    plain = _area(session, event_type, mel, "Parking", "EOI-NAMES-0", parent=root, depth=1)
    spaced = _area(session, event_type, mel, " parking ", "EOI-NAMES-1", parent=root, depth=1)
    session.add_all(
        [
            Seva(sevadar_id=first.id, event_id=event.id, seva_area_id=plain.id),
            Seva(sevadar_id=second.id, event_id=event.id, seva_area_id=spaced.id),
        ]
    )
    session.commit()
    sync(session, feed([item(1, "999", "ZZ")]))
    authz_client.set_user(user_with(session, "names@sims.org.au", (Role.VIEWER, mel.id)))

    coverage = authz_client.get(COVERAGE).json()
    assert coverage["satsang_areas"] == [
        {"area": "Parking", "total": 2, "submitted": 0, "missing": 2}
    ]
    for shown in ("Parking", "PARKING", "  parking "):
        params = {"eoi": "not_submitted", "seva_category": "Satsang", "seva_area": shown}
        assert authz_client.get(LIST, params=params).json()["total"] == 2


# ---------------------------------------------------------------------------
# Last tour seva
# ---------------------------------------------------------------------------


def _tour_area(session, event_type, centre, name, code):
    category = _area(session, event_type, centre, "Master Tour", f"{code}-C")
    return _area(session, event_type, centre, name, code, parent=category, depth=1)


def test_last_tour_seva_column_and_filter(authz_client, session, people, centres):
    mel, _ = centres
    tour = _event_type(session, MASTER_TOUR_EVENT_TYPE_CODE, "Master Tour")
    other = _event_type(session, "regular_seva", "Regular Seva")
    events = {
        year: _event(
            session,
            mel,
            tour,
            f"Master Tour Melbourne {year}",
            start_date=date(year, 4, 1),
        )
        for year in (2025, 2026)
    }
    regular = _event(session, mel, other, "Regular Seva Melbourne")
    parking = _tour_area(session, tour, mel, "Parking", "T-PARK")
    kitchen = _tour_area(session, tour, mel, "Kitchen/Tea", "T-KIT")
    cleaning = _tour_area(session, tour, mel, "Cleaning", "T-CLEAN")
    session.add_all(
        [
            Seva(
                sevadar_id=people["asha"].id,
                event_id=events[2025].id,
                seva_area_id=parking.id,
                start_date=date(2025, 6, 4),
            ),
            Seva(
                sevadar_id=people["asha"].id,
                event_id=events[2026].id,
                seva_area_id=kitchen.id,
                start_date=date(2026, 4, 13),
                status=SevaStatus.CLOSED,
                role=SevaRole.SECOND_INCHARGE,
            ),
            Seva(
                sevadar_id=people["bina"].id,
                event_id=events[2025].id,
                seva_area_id=cleaning.id,
                start_date=date(2025, 6, 4),
            ),
            # Regular (non-tour) seva never counts, even if newer.
            Seva(
                sevadar_id=people["bina"].id,
                event_id=regular.id,
                seva_area_id=parking.id,
                start_date=date(2026, 9, 1),
            ),
            Seva(
                sevadar_id=people["chetan"].id,
                event_id=events[2026].id,
                seva_area_id=parking.id,
                start_date=date(2026, 4, 13),
                deleted_at=utc_now(),
            ),
        ]
    )
    session.commit()
    _national(session, authz_client)

    body = authz_client.get(LIST).json()
    rows = {row["legacy_sevadar_id"]: row for row in body["items"]}
    assert rows[101]["last_tour_seva"] == {
        "event": "Master Tour Melbourne 2026",
        "year": 2026,
        "category": "Master Tour",
        "area": "Kitchen/Tea",
        "sub_area": None,
        "role": "SECOND_INCHARGE",
    }
    assert rows[202]["last_tour_seva"]["area"] == "Cleaning"
    assert rows[303]["last_tour_seva"] is None
    assert body["last_tour_areas"] == ["Cleaning", "Kitchen/Tea"]

    def names(value):
        params = {"last_tour": value}
        return [
            row["display_name"] for row in authz_client.get(LIST, params=params).json()["items"]
        ]

    assert names("kitchen/tea") == ["Asha Rao"]
    assert names("  Cleaning ") == ["Bina Singh"]
    assert names("any") == ["Asha Rao", "Bina Singh"]
    assert names("none") == ["Chetan Das", "Dev Old", "Sydney Person"]


def test_last_tour_prefers_the_newer_tour_even_when_its_seva_is_undated(
    authz_client, session, people, centres
):
    mel, _ = centres
    tour = _event_type(session, MASTER_TOUR_EVENT_TYPE_CODE, "Master Tour")
    # Like the migrated data: the tour events carry no dates, only the year in their name.
    events = {
        year: _event(session, mel, tour, f"Master Tour Melbourne {year}") for year in (2025, 2026)
    }
    others = _tour_area(session, tour, mel, "Others", "T-OTH")
    water = _tour_area(session, tour, mel, "Water and Fruits", "T-WATER")
    session.add_all(
        [
            Seva(
                sevadar_id=people["asha"].id,
                event_id=events[2025].id,
                seva_area_id=others.id,
                start_date=date(2025, 6, 4),
            ),
            Seva(
                sevadar_id=people["asha"].id,
                event_id=events[2026].id,
                seva_area_id=water.id,
                status=SevaStatus.CLOSED,
            ),
            Seva(sevadar_id=people["bina"].id, event_id=events[2026].id, seva_area_id=water.id),
        ]
    )
    session.commit()
    _national(session, authz_client)

    rows = {row["legacy_sevadar_id"]: row for row in authz_client.get(LIST).json()["items"]}
    assert (rows[101]["last_tour_seva"]["area"], rows[101]["last_tour_seva"]["year"]) == (
        "Water and Fruits",
        2026,
    )
    assert rows[202]["last_tour_seva"]["year"] == 2026
    names = [
        row["display_name"]
        for row in authz_client.get(LIST, params={"last_tour": "Water and Fruits"}).json()["items"]
    ]
    assert names == ["Asha Rao", "Bina Singh"]


# ---------------------------------------------------------------------------
# Answers
# ---------------------------------------------------------------------------


def test_answer_filters(authz_client, session, people):
    _national(session, authz_client)

    def legacy(*filters, **params):
        params["answer"] = list(filters)
        return [
            row["legacy_sevadar_id"]
            for row in authz_client.get(LIST, params=params).json()["items"]
        ]

    assert legacy(f"{Q_QA}:yes") == [101, 505]
    assert legacy(f"{Q_QA}:no") == [303]
    assert legacy(f"{Q_QA}:answered") == [101, 303, 505]
    # Unknown answers (older feed rows) and people without an EOI never match.
    assert legacy(f"{Q_QA}:unanswered") == [404]
    assert legacy(f"{Q_SEVA}:option:Kitchen") == [101]
    assert legacy(f"{Q_COMMENT}:option:Friday only") == [303]
    assert legacy(f"{Q_QA}:yes", f"{Q_SAT}:yes") == [101]
    body = authz_client.get(LIST, params={"answer": [f"{Q_QA}:yes"]}).json()
    assert body["counts"] == {"all": 2, "submitted": 2, "not_submitted": 0}

    for bad in ("nocolon", f"{Q_QA}:maybe", f"{Q_QA}:option:", ":yes", "x" * 40 + ":yes"):
        assert authz_client.get(LIST, params={"answer": [bad]}).status_code == 422, bad
    too_many = [f"{Q_QA}:yes"] * 21
    assert authz_client.get(LIST, params={"answer": too_many}).status_code == 422


# ---------------------------------------------------------------------------
# Gender and age
# ---------------------------------------------------------------------------


def _set_person(session, sevadar: Sevadar, *, gender=None, birth_year=None) -> None:
    sangat = session.get(Sangat, sevadar.sangat_id)
    sangat.gender = gender
    sevadar.birth_year = birth_year
    session.add_all([sangat, sevadar])
    session.commit()


def test_gender_and_age_next_to_the_name(authz_client, session, people, centres):
    mel, _ = centres
    this_year = _today(session, mel).year
    female, male = GenderEnum.FEMALE, GenderEnum.MALE
    _set_person(session, people["asha"], gender=female, birth_year=this_year - 34)
    # Legacy placeholder year, shown as recorded.
    _set_person(session, people["bina"], gender=female, birth_year=1900)
    _set_person(session, people["chetan"], gender=male)
    _set_person(session, people["syd"], gender=male, birth_year=this_year - 50)

    _national(session, authz_client)
    rows = {row["legacy_sevadar_id"]: row for row in authz_client.get(LIST).json()["items"]}
    assert (rows[101]["gender"], rows[101]["age"]) == ("F", 34)
    assert (rows[202]["gender"], rows[202]["age"]) == ("F", this_year - 1900)
    assert (rows[303]["gender"], rows[303]["age"]) == ("M", None)
    assert (rows[505]["gender"], rows[505]["age"]) == ("M", 50)
    assert (rows[999]["gender"], rows[999]["age"]) == (None, None)
    assert (rows[404]["gender"], rows[404]["age"]) == (None, None)  # not recorded

    def legacy(band):
        params = {"age_band": band}
        return [
            row["legacy_sevadar_id"]
            for row in authz_client.get(LIST, params=params).json()["items"]
        ]

    # Asha 34, Bina 126 (placeholder 1900), Chetan no birth year, Sydney 50.
    assert legacy("18_50") == [101, 505]
    assert legacy("over_50") == [202]
    assert legacy("under_18") == []
    _set_person(session, people["asha"], gender=female, birth_year=this_year - 17)
    _set_person(session, people["syd"], gender=male, birth_year=this_year - 51)
    assert legacy("under_18") == [101]
    assert legacy("over_50") == [202, 505]
    assert authz_client.get(LIST, params={"age_band": "40s"}).status_code == 422

    def by_gender(value, **extra):
        params = {"gender": value, **extra}
        return [
            row["legacy_sevadar_id"]
            for row in authz_client.get(LIST, params=params).json()["items"]
        ]

    assert by_gender("F") == [101, 202]
    assert by_gender("M") == [303, 505]
    assert by_gender("M", age_band="over_50") == [505]
    for bad in ("X", "O", "female"):
        assert authz_client.get(LIST, params={"gender": bad}).status_code == 422, bad
    _set_person(session, people["asha"], gender=female, birth_year=this_year - 34)
    _set_person(session, people["syd"], gender=male, birth_year=this_year - 50)

    # Hidden outside the caller's scope, like the name.
    authz_client.set_user(user_with(session, "mel2@sims.org.au", (Role.CENTRE_ADMIN, mel.id)))
    rows = {row["legacy_sevadar_id"]: row for row in authz_client.get(LIST).json()["items"]}
    assert (rows[505]["gender"], rows[505]["age"]) == (None, None)
    assert rows[101]["age"] == 34
    # ...and the age and gender filters never match the hidden person.
    assert legacy("18_50") == [101]
    assert by_gender("M") == [303]


# ---------------------------------------------------------------------------
# Access
# ---------------------------------------------------------------------------


@pytest.mark.authorisation_unit
@pytest.mark.parametrize(
    "role, centre, expected",
    [
        (Role.VIEWER, "MEL", 200),
        (Role.COORDINATOR, "MEL", 200),
        (Role.CENTRE_ADMIN, "SYD", 403),
        (Role.VIEWER, None, 403),
    ],
)
def test_sevadars_rbac(authz_client, session, centres, role, centre, expected):
    mel, syd = centres
    ids = {"MEL": mel.id, "SYD": syd.id, None: None}
    authz_client.set_user(user_with(session, "rbac@sims.org.au", (role, ids[centre])))
    assert authz_client.get(LIST).status_code == expected
    assert authz_client.get(COVERAGE).status_code == expected
