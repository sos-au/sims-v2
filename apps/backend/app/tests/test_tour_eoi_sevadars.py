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
from app.models.base import new_uuid
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat, SangatStatus
from app.models.seva import Seva, SevaRole, SevaStatus
from app.models.seva_area import MASTER_TOUR_EVENT_TYPE_CODE, Event, EventType, SevaArea
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.tour_allocation import TourEventSevaDay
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


def test_existing_feed_card_id_drives_allocation_and_coverage_without_guessing(
    authz_client, session, centres
):
    mel, _ = centres
    legacy = make_sevadar(session, mel, 501, "Test", "Legacy", status=ACTIVE)
    card = make_sevadar(session, mel, None, "Test", "Card", status=ACTIVE)
    reference = "3000299"
    card.card_id = reference
    session.add(card)
    tour = _event(session, mel, _event_type(session, MASTER_TOUR_EVENT_TYPE_CODE, "Tour"), "Tour")
    event, areas = _coverage_taxonomy(session, mel)
    for person in (legacy, card):
        session.add(Seva(sevadar_id=person.id, event_id=event.id, seva_area_id=areas["audio"].id))
    session.commit()
    _national(session, authz_client)

    def checked() -> tuple[set[str], dict]:
        missing = authz_client.get(LIST, params={"eoi": "not_submitted"})
        coverage = authz_client.get(COVERAGE)
        assert missing.status_code == coverage.status_code == 200
        missing_ids = {row["sevadar_id"] for row in missing.json()["items"]}
        return missing_ids, coverage.json()["satsang_areas"][0]

    def board():
        workspace = authz_client.get(
            f"{API}/tour-eoi/allocation/melbourne", params={"event_id": tour.id}
        )
        assert workspace.status_code == 200
        return workspace.json()["candidates"]

    # Only the existing v1 feed's external_reference_id is sent: the card owner
    # has no v1 sevadar ID. The card is a SIMS database field, not a feed field.
    source = feed([item(1, reference, "T.C.")])
    sync(session, source)
    missing, area = checked()
    assert missing == {legacy.id}
    assert (area["submitted"], area["missing"]) == (1, 1)
    assert [(r["sevadar_id"], r["external_reference_id"]) for r in board()] == [
        (card.id, reference)
    ]

    # Another person now owns the exact same number as a legacy ID. Nothing
    # changed upstream, and the initials still fit the card holder, not them.
    legacy.simsv1_sevadar_id = int(reference)
    session.add(legacy)
    session.commit()
    sync(session, source)
    missing, area = checked()
    assert missing == {legacy.id, card.id}
    assert (area["submitted"], area["missing"]) == (0, 2)
    unresolved = authz_client.get(LIST, params={"match_status": "AMBIGUOUS"}).json()["items"]
    assert len(unresolved) == 1 and unresolved[0]["sevadar_id"] is None
    assert board() == []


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


def test_only_national_admin_can_view_cross_centre_sims_details(
    authz_client, session, people, centres
):
    mel, _ = centres
    authz_client.set_user(user_with(session, "mel@sims.org.au", (Role.CENTRE_ADMIN, mel.id)))
    assert authz_client.get(LIST).status_code == 200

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


def test_months_before_clamps_to_month_end():
    from app.api.routes.tour_eoi import _months_before

    assert _months_before(date(2026, 11, 15), 12) == date(2025, 11, 15)
    assert _months_before(date(2026, 11, 15), 6) == date(2026, 5, 15)
    assert _months_before(date(2026, 11, 15), 1) == date(2026, 10, 15)
    assert _months_before(date(2026, 1, 31), 1) == date(2025, 12, 31)
    assert _months_before(date(2026, 3, 31), 1) == date(2026, 2, 28)
    assert _months_before(date(2024, 3, 31), 1) == date(2024, 2, 29)  # leap year
    assert _months_before(date(2024, 2, 29), 12) == date(2023, 2, 28)
    assert _months_before(date(2026, 1, 15), 6) == date(2025, 7, 15)  # across a year


def test_attendance_period_windows(authz_client, session, people, centres):
    mel, _ = centres
    today = _today(session, mel)
    asha = people["asha"]
    # Distinct days at known offsets from today.
    for days_ago in (0, 10, 40, 100, 200, 300, 500):
        _attend(session, asha, mel, [days_ago])
    _national(session, authz_client)

    def count(**params):
        body = authz_client.get(LIST, params=params).json()
        rows = {row["legacy_sevadar_id"]: row for row in body["items"]}
        return rows[101]["attendance_12m"], body

    # Default and explicit 12m agree: everything within a year, not the 500-day-old one.
    assert count()[0] == 6
    assert count(attendance_period="12m")[0] == 6
    assert count(attendance_period="6m")[0] == 4  # 0, 10, 40, 100 (200 is beyond 6 months)
    assert count(attendance_period="1m")[0] == 2  # 0, 10 (40 days is beyond a month)

    value, body = count(attendance_period="6m")
    assert body["attendance_period"] == "6m"
    assert body["attendance_to"] is None
    assert body["attendance_from"] == str(_months_back(today, 6))
    assert count()[1]["attendance_period"] == "12m"


def _months_back(today, months):
    from app.api.routes.tour_eoi import _months_before

    return _months_before(today, months)


def test_attendance_custom_range_is_inclusive_and_combines_with_day_and_count(
    authz_client, session, people, centres
):
    mel, _ = centres
    today = _today(session, mel)
    asha, bina = people["asha"], people["bina"]
    _attend(session, asha, mel, [5, 20, 21, 22, 60])
    _attend(session, bina, mel, [21])
    _national(session, authz_client)
    start, end = today - timedelta(days=22), today - timedelta(days=20)

    def get(**params):
        return authz_client.get(
            LIST,
            params={
                "attendance_period": "custom",
                "attendance_from": str(start),
                "attendance_to": str(end),
                **params,
            },
        )

    body = get().json()
    rows = {row["legacy_sevadar_id"]: row for row in body["items"]}
    assert rows[101]["attendance_12m"] == 3  # the 20th, 21st and 22nd day back
    assert rows[202]["attendance_12m"] == 1
    assert (body["attendance_period"], body["attendance_from"], body["attendance_to"]) == (
        "custom",
        str(start),
        str(end),
    )
    # A single-day range works, and the attendance count filter applies to the window.
    one_day = get(attendance_from=str(end), attendance_to=str(end)).json()
    assert {r["legacy_sevadar_id"]: r["attendance_12m"] for r in one_day["items"]}[101] == 1
    assert [r["legacy_sevadar_id"] for r in get(attendance_min=2).json()["items"]] == [101]
    # A range entirely outside any attendance counts nobody.
    empty = get(
        attendance_from=str(today - timedelta(days=900)),
        attendance_to=str(today - timedelta(days=800)),
    ).json()
    assert {r["attendance_12m"] for r in empty["items"] if r["attendance_12m"] is not None} == {0}
    # A custom range may reach further back than twelve months.
    far = get(
        attendance_from=str(today - timedelta(days=400)),
        attendance_to=str(today - timedelta(days=300)),
    )
    assert far.status_code == 200


def test_attendance_custom_range_respects_weekday_filter(authz_client, session, people, centres):
    mel, _ = centres
    today = _today(session, mel)
    last_sunday = today - timedelta(days=(today.weekday() + 1) % 7)
    asha = people["asha"]
    for day in (last_sunday, last_sunday - timedelta(days=1), last_sunday - timedelta(days=7)):
        session.add(
            SevadarAttendance(
                sevadar_id=asha.id,
                centre_id=mel.id,
                business_day=day,
                start_time=datetime.combine(day, datetime.min.time(), tzinfo=UTC),
            )
        )
    session.commit()
    _national(session, authz_client)
    params = {
        "attendance_period": "custom",
        "attendance_from": str(last_sunday - timedelta(days=7)),
        "attendance_to": str(last_sunday),
    }

    def count(**extra):
        body = authz_client.get(LIST, params={**params, **extra}).json()
        return {r["legacy_sevadar_id"]: r["attendance_12m"] for r in body["items"]}[101]

    assert count() == 3
    assert count(attendance_day="sunday") == 2
    assert count(attendance_day="saturday") == 1


def test_attendance_period_rejects_inconsistent_parameters(authz_client, session, people, centres):
    _national(session, authz_client)
    for params in (
        {"attendance_period": "custom"},
        {"attendance_period": "custom", "attendance_from": "2026-01-01"},
        {"attendance_period": "custom", "attendance_to": "2026-01-01"},
        {
            "attendance_period": "custom",
            "attendance_from": "2026-02-01",
            "attendance_to": "2026-01-01",
        },
        {
            "attendance_period": "custom",
            "attendance_from": "not-a-date",
            "attendance_to": "2026-01-01",
        },
        {"attendance_period": "6m", "attendance_from": "2026-01-01"},
        {"attendance_from": "2026-01-01", "attendance_to": "2026-02-01"},
        {"attendance_period": "3m"},
    ):
        assert authz_client.get(LIST, params=params).status_code == 422, params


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


def test_existing_seva_includes_pool_excludes_register_and_inactive(
    authz_client, session, people, centres
):
    mel, _ = centres
    asha = people["asha"]
    regular = _event_type(session, "EOI-REG", "EOI regular seva")
    event = _event(session, mel, regular, "Regular Satsang")
    # Match production: Pool sits under Property, with a leaf team under it.
    property_category = _area(session, regular, mel, "Property", "EOI-PROP")
    facilities = _area(session, regular, mel, "Facilities", "EOI-FAC")
    pool = _area(session, regular, mel, "Pool", "EOI-POOL", parent=property_category, depth=1)
    transport = _area(
        session, regular, mel, "Transport", "EOI-TRANSPORT", parent=facilities, depth=1
    )
    register = _area(
        session, regular, mel, "Attendance Register", "EOI-REG-AREA", parent=facilities, depth=1
    )
    pool_team = _area(session, regular, mel, "Pool", "EOI-POOL-TEAM", parent=pool, depth=2)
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
            Seva(sevadar_id=asha.id, event_id=event.id, seva_area_id=pool_team.id),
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
        },
        {
            "category": "Property",
            "area": "Pool",
            "sub_area": "Pool",
            "role": "SEVADAR",
        },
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


def test_retained_submission_counts_only_for_independent_report_readers(
    authz_client, session, centres
):
    mel, _ = centres
    applicant = make_sevadar(session, mel, 101, "Test", "Applicant", status=ACTIVE)
    event, areas = _coverage_taxonomy(session, mel)
    session.add(Seva(sevadar_id=applicant.id, event_id=event.id, seva_area_id=areas["kitchen"].id))
    session.commit()
    sync(session, feed([item(1, "101", "TA")]))
    # The guard retains the match for ordinary reporting after an empty snapshot.
    assert sync(session, feed([])).warning
    for roles, submitted in (
        ([(Role.TOUR_COORDINATOR, mel.id)], 0),
        ([(Role.TOUR_COORDINATOR, mel.id), (Role.VIEWER, mel.id)], 1),
    ):
        authz_client.set_user(user_with(session, f"report-{submitted}@example.test", *roles))
        assert authz_client.get(LIST).json()["counts"]["submitted"] == submitted
        assert authz_client.get(COVERAGE).json()["satsang_areas"] == [
            {"area": "Kitchen", "total": 1, "submitted": submitted, "missing": 1 - submitted}
        ]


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
    authz_client.set_user(user_with(session, "coverage@sims.org.au", (Role.NATIONAL_ADMIN, None)))

    body = authz_client.get(COVERAGE).json()
    assert body["centre"] == {"id": mel.id, "name": "Melbourne"}
    assert body["status"]["last_run"]["status"] == "SUCCEEDED"
    assert body["categories"] == ["Satsang", "Property"]
    assert body["areas"] == [
        {"category": "Property", "area": "Cleaning"},
        {"category": "Satsang", "area": "Audio Visual"},
        {"category": "Satsang", "area": "Kitchen"},
    ]
    assert body["sub_areas"] == [
        {"category": "Satsang", "area": "Audio Visual", "sub_area": "Sound desk"},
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
    # Sub-area (the team) narrows within an area, matched case-insensitively.
    assert legacy(
        seva_category="Satsang", seva_area="Audio Visual", seva_sub_area="sound DESK"
    ) == [
        101,
        202,
    ]
    assert legacy(seva_category="Satsang", seva_area="Kitchen", seva_sub_area="Sound desk") == []
    assert authz_client.get(LIST, params={"seva_category": "Spiritual"}).status_code == 422


def test_seva_filter_requires_national_admin_for_cross_centre_sevadars(
    authz_client, session, centres
):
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
    assert authz_client.get(LIST).status_code == 200
    # Sydney sevadar's data is filtered out for MEL-scoped users.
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
    authz_client.set_user(user_with(session, "names@sims.org.au", (Role.NATIONAL_ADMIN, None)))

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
                sevadar_id=people["asha"].id,
                event_id=events[2026].id,
                seva_area_id=parking.id,
                start_date=date(2026, 4, 11),
            ),
            TourEventSevaDay(
                allocation_id=new_uuid(),
                submission_id=new_uuid(),
                source_location_slug="melbourne",
                display_name="A.R.",
                area_label="Cleaning",
                event_id=events[2026].id,
                seva_area_id=cleaning.id,
                sevadar_id=people["asha"].id,
                service_date=date(2026, 4, 12),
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
    assert [(entry["year"], entry["area"]) for entry in rows[101]["tour_seva_history"]] == [
        (2026, "Kitchen/Tea"),
        (2026, "Cleaning"),
        (2026, "Parking"),
        (2025, "Parking"),
    ]
    assert rows[303]["tour_seva_history"] == []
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


def test_age_bands_do_not_overlap_and_cover_every_age(authz_client, session, people, centres):
    mel, _ = centres
    this_year = _today(session, mel).year
    cases = {
        17: "under_18",
        18: "18_40",
        40: "18_40",
        41: "40_50",
        50: "40_50",
        51: "50_60",
        60: "50_60",
        61: "60_70",
        70: "60_70",
        71: "over_70",
    }
    _national(session, authz_client)
    for age, expected in cases.items():
        _set_person(session, people["asha"], gender=GenderEnum.FEMALE, birth_year=this_year - age)
        matching = [
            band
            for band in ("under_18", "18_40", "40_50", "50_60", "60_70", "over_70")
            if 101
            in [
                row["legacy_sevadar_id"]
                for row in authz_client.get(LIST, params={"age_band": band}).json()["items"]
            ]
        ]
        assert matching == [expected], age


def test_custom_age_range(authz_client, session, people, centres):
    mel, _ = centres
    this_year = _today(session, mel).year
    _set_person(session, people["asha"], gender=GenderEnum.FEMALE, birth_year=this_year - 34)
    _set_person(session, people["syd"], gender=GenderEnum.MALE, birth_year=this_year - 50)
    _set_person(session, people["chetan"], gender=GenderEnum.MALE)  # no birth year
    _national(session, authz_client)

    def legacy(**extra):
        params = {"age_band": "custom", **extra}
        return [
            row["legacy_sevadar_id"]
            for row in authz_client.get(LIST, params=params).json()["items"]
        ]

    assert legacy(age_min=30, age_max=40) == [101]
    assert legacy(age_min=34, age_max=50) == [101, 505]  # bounds are inclusive
    assert legacy(age_min=35, age_max=49) == []
    assert legacy(age_min=45) == [505]  # open-ended
    assert legacy(age_min=0) == [101, 505]  # unknown ages still never match
    assert legacy(age_max=34) == [101]  # unknown ages never match
    assert legacy(age_min=34, age_max=34) == [101]


def test_age_filter_rejects_inconsistent_parameters(authz_client, session, people, centres):
    _national(session, authz_client)
    for params in (
        {"age_band": "custom"},  # nothing to filter on
        {"age_band": "custom", "age_min": 50, "age_max": 40},
        {"age_band": "custom", "age_min": -1},
        {"age_band": "custom", "age_max": 121},
        {"age_band": "18_40", "age_min": 20},  # bounds only belong to custom
        {"age_max": 30},
    ):
        assert authz_client.get(LIST, params=params).status_code == 422, params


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
    assert legacy("18_40") == [101]
    assert legacy("40_50") == [505]
    assert legacy("50_60") == []
    assert legacy("over_70") == [202]
    assert legacy("under_18") == []
    _set_person(session, people["asha"], gender=female, birth_year=this_year - 17)
    _set_person(session, people["syd"], gender=male, birth_year=this_year - 51)
    assert legacy("under_18") == [101]
    assert legacy("50_60") == [505]
    assert legacy("over_70") == [202]
    for removed in ("40s", "18_50", "over_50"):
        assert authz_client.get(LIST, params={"age_band": removed}).status_code == 422, removed

    def by_gender(value, **extra):
        params = {"gender": value, **extra}
        return [
            row["legacy_sevadar_id"]
            for row in authz_client.get(LIST, params=params).json()["items"]
        ]

    assert by_gender("F") == [101, 202]
    assert by_gender("M") == [303, 505]
    assert by_gender("M", age_band="50_60") == [505]
    for bad in ("X", "O", "female"):
        assert authz_client.get(LIST, params={"gender": bad}).status_code == 422, bad
    _set_person(session, people["asha"], gender=female, birth_year=this_year - 34)
    _set_person(session, people["syd"], gender=male, birth_year=this_year - 50)

    authz_client.set_user(user_with(session, "mel2@sims.org.au", (Role.CENTRE_ADMIN, mel.id)))
    assert authz_client.get(LIST).status_code == 200


# ---------------------------------------------------------------------------
# Access
# ---------------------------------------------------------------------------


@pytest.mark.authorisation_unit
@pytest.mark.parametrize(
    "role, centre, expected",
    [
        (Role.NATIONAL_ADMIN, None, 200),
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
