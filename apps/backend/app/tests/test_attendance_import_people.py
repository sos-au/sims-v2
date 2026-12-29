"""Import review by person: groups, summary, search, person match and bulk actions."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from fastapi import HTTPException
from sqlmodel import Session, select

from app.core.time import utc_now
from app.models.attendance import SevadarAttendance
from app.models.attendance_reconciliation import (
    AcceptClearItem,
    ActionResult,
    AttendanceImportAction,
    AttendanceMatchCandidate,
    IntakeRecordState,
    PersonGroupRead,
)
from app.models.base import new_uuid
from app.models.centre import Centre
from app.models.file import File
from app.models.identifier_alias import IdentifierType
from app.models.operational_placement import SevadarOperationalPlacement
from app.models.role_enum import Role, permission_id
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import RolePermission, User, UserCentreRole
from app.services import attendance_import_matcher as matcher
from app.services import attendance_import_people as people_service
from app.services.attendance_import_actions import (
    RowRef,
    delete_records,
    match_records,
    set_tag,
    undo_action,
    undo_records,
)
from app.services.attendance_import_bulk import apply_accept_clear, preview_accept_clear
from app.services.attendance_import_people import (
    PERSON_CAP,
    PeopleFilters,
    import_summary,
    list_people,
    match_person,
    people_table,
    search_sevadars,
)
from app.services.auth import EffectiveAccess
from app.services.identifiers import create_external_alias
from app.tests.test_attendance_import_actions import (
    API,
    CHECK_IN,
    _attendance,
    _fresh,
    _route_user,
    _row,
    _sevadar,
    _upload,
    _world,
)

pytestmark = pytest.mark.unit

UNAVAILABLE = "Accept clear matches is not available until the safety threshold is set."


def _day(n: int):
    return CHECK_IN + timedelta(days=n)


def _people(session: Session, centre_id: str, view: str = "review") -> list[PersonGroupRead]:
    return list_people(session, centre_id=centre_id, view=view, limit=100).items  # type: ignore[arg-type]


def _names(groups: list[PersonGroupRead]) -> list[str | None]:
    return [group.first_name for group in groups]


@pytest.fixture
def threshold(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(matcher, "BULK_ACCEPT_MIN_SCORE", 0.5)
    monkeypatch.setattr(matcher, "BULK_ACCEPT_MARGIN", 0.05)


def test_people_groups_rows_by_typed_person(session: Session) -> None:
    centre, actor = _world(session)
    _upload(
        session,
        centre.id,
        actor,
        [
            _row("1", at=_day(0)),
            _row("2", at=_day(5)),
            _row("3", at=_day(2)),
            _row("4", first="Ravi", last="Bedi", mobile="0400 000 009"),
        ],
    )

    page = list_people(session, centre_id=centre.id, view="review")

    assert page.total == 2
    big, small = page.items
    assert (big.first_name, big.row_count, small.row_count) == ("Asha", 3, 1)
    assert (big.first_event_time, big.last_event_time) == (_day(0), _day(5))
    assert len(big.rows) == 3
    assert big.rows[0].row_version == 1
    assert big.person_key != small.person_key


def test_review_view_hides_all_tagged_persons_and_contractor_view_shows_them(
    session: Session,
) -> None:
    centre, actor = _world(session)
    records = _upload(
        session,
        centre.id,
        actor,
        [
            _row("1", first="Tom", last="Courier", mobile="0499 000 009"),
            _row("2", first="Tom", last="Courier", mobile="0499 000 009", at=_day(1)),
            _row("3", first="Neha", last="Grewal", mobile="0433 000 111"),
            _row("4", first="Mixed", last="Person", mobile="0433 000 222"),
            _row("5", first="Mixed", last="Person", mobile="0433 000 222", at=_day(1)),
        ],
    )
    by_ref = {record.source_row_reference: record for record in records}
    set_tag(
        session,
        centre_id=centre.id,
        record_ids=[by_ref["1"].id, by_ref["2"].id, by_ref["4"].id],
        likely_contractor=True,
        actor_id=actor,
    )
    session.commit()

    review = _people(session, centre.id)
    contractor = _people(session, centre.id, "contractor")

    assert sorted(_names(review), key=str) == ["Mixed", "Neha"]
    assert _names(contractor) == ["Tom"]
    mixed = next(group for group in review if group.first_name == "Mixed")
    assert (mixed.row_count, mixed.tagged_count) == (2, 1)
    assert contractor[0].tagged_count == 2


def test_people_order_groups_by_match_type_then_newest_check_in(session: Session) -> None:
    centre, actor = _world(session)
    _sevadar(session, centre.id, "Asha", "Singh", mobile="0400 000 001")
    _sevadar(session, centre.id, "Meera", "Kaur", mobile="0400 000 002")
    _sevadar(session, centre.id, "Ravi", "Bedi", mobile="0400 000 003")
    rows = [
        # Clear, one check-in, the newest of the clear people.
        _row("1", first="Asha", last="Singh", mobile="0400 000 001", at=_day(9)),
        # Clear, three older check-ins.
        *[
            _row(f"2{n}", first="Meera", last="Kaur", mobile="0400 000 002", at=_day(n))
            for n in range(3)
        ],
        # Same mobile as Ravi Bedi, another first name: a contact suggestion, not clear.
        # Newer than Meera Kaur and older than Ravi Bedy, so only the groups put him between them.
        _row("3", first="Rajiv", last="Bedi", mobile="0400 000 003", at=_day(4)),
        # Name only, the stronger suggestion, older check-ins.
        *[
            _row(f"4{n}", first="Ravi", last="Bedi", mobile="0411 111 111", at=_day(n))
            for n in range(2)
        ],
        # Name only, the weaker suggestion, a newer check-in.
        _row("5", first="Ravi", last="Bedy", mobile="0422 222 222", at=_day(5)),
        # No suggestion, many older check-ins.
        *[
            _row(f"6{n}", first="Zed", last="Qux", mobile="0433 333 333", at=_day(n))
            for n in range(6)
        ],
        # No suggestion, one newer check-in.
        _row("7", first="Yan", last="Quo", mobile="0444 444 444", at=_day(7)),
    ]
    _upload(session, centre.id, actor, rows)

    groups = _people(session, centre.id)

    assert [(g.first_name, g.last_name) for g in groups] == [
        ("Asha", "Singh"),
        ("Meera", "Kaur"),
        ("Rajiv", "Bedi"),
        ("Ravi", "Bedy"),
        ("Ravi", "Bedi"),
        ("Yan", "Quo"),
        ("Zed", "Qux"),
    ]
    assert [g.clear for g in groups[:3]] == [True, True, False]
    assert "mobile_exact" in groups[2].candidates[0].signals
    bedy, bedi = groups[3], groups[4]
    for group in (bedy, bedi):
        assert not {"mobile_exact", "email_exact"} & set(group.candidates[0].signals)
    stats = people_service.load_stats(session, centre_id=centre.id).people
    score = {key: stats[key].candidates[0].score for key in (bedy.person_key, bedi.person_key)}
    assert score[bedy.person_key] < score[bedi.person_key]
    assert groups[5].candidates == groups[6].candidates == []


def test_order_key_puts_a_person_without_a_date_last_in_the_group() -> None:
    dated = people_service.PersonStat("b", 1, 0, 0, _day(0), _day(0))
    undated = people_service.PersonStat("a", 5, 0, 0, None, None)

    ordered = sorted([undated, dated], key=people_service.order_key)

    assert [stat.person_key for stat in ordered] == ["b", "a"]


def test_person_with_a_warning_is_not_clear(session: Session) -> None:
    centre, actor = _world(session)
    _sevadar(session, centre.id)
    warned = _row("1", at=_day(0))
    warned.parser_warnings = ["ambiguous_dst_checkin"]
    _upload(session, centre.id, actor, [warned, _row("2", at=_day(1))])

    [group] = _people(session, centre.id)

    assert group.warning_count == 1
    assert group.clear is False
    assert group.candidates


def test_summary_counts_each_state(session: Session) -> None:
    centre, actor = _world(session)
    sevadar = _sevadar(session, centre.id)
    records = _upload(
        session,
        centre.id,
        actor,
        [
            _row("1", first="Neha", last="Grewal", mobile="0433 000 111"),
            _row("2", first="Neha", last="Grewal", mobile="0433 000 111", at=_day(1)),
            _row("3", first="Tom", last="Courier", mobile="0499 000 009"),
            _row("4", at=_day(3)),
            _row("5", at=_day(4)),
            _row("6", first="Del", last="Eted", mobile="0455 000 001"),
            _row("7", first="Bad", last="Row", mobile="0455 000 002"),
        ],
    )
    by_ref = {record.source_row_reference: record for record in records}
    set_tag(
        session,
        centre_id=centre.id,
        record_ids=[by_ref["3"].id],
        likely_contractor=True,
        actor_id=actor,
    )
    match_records(
        session,
        centre_id=centre.id,
        target_id=sevadar.id,
        rows=[RowRef(by_ref["4"].id, by_ref["4"].row_version)],
        actor_id=actor,
        kind="MATCH",
    )
    existing = _attendance(session, sevadar, centre.id, _day(4))
    assert existing.id
    match_records(
        session,
        centre_id=centre.id,
        target_id=sevadar.id,
        rows=[RowRef(by_ref["5"].id, _fresh(session, by_ref["5"]).row_version)],
        actor_id=actor,
        kind="MATCH",
    )
    delete_records(
        session,
        centre_id=centre.id,
        rows=[RowRef(by_ref["6"].id, by_ref["6"].row_version)],
        actor_id=actor,
        reason_code="TEST_OR_JUNK",
        reason_text=None,
    )
    session.commit()

    summary = import_summary(session, centre_id=centre.id)

    assert (summary.review_people, summary.review_rows) == (2, 3)
    assert (summary.contractor_people, summary.contractor_rows) == (1, 1)
    assert summary.matched_rows == 1
    assert summary.already_recorded_rows == 1
    assert summary.deleted_rows == 1
    assert summary.invalid_rows == 0
    assert (summary.bulk_people, summary.bulk_rows) == (0, 0)


def test_summary_counts_invalid_and_bulk_people(session: Session, threshold: None) -> None:
    centre, actor = _world(session)
    _sevadar(session, centre.id)
    bad = _row("9", first="Bad", last="Row", mobile="0455 000 002")
    bad.parser_warnings = ["missing_checkin_time"]
    _upload(session, centre.id, actor, [_row("1"), _row("2", at=_day(1)), bad])

    summary = import_summary(session, centre_id=centre.id)

    assert summary.invalid_rows == 1
    assert (summary.bulk_people, summary.bulk_rows) == (1, 2)
    assert (summary.review_people, summary.review_rows) == (1, 2)


def test_sevadar_search_finds_any_status_by_name_or_mobile(session: Session) -> None:
    centre, _ = _world(session)
    closed = _sevadar(
        session, centre.id, "Rajesh", "Kumar", mobile="0411 222 333", status=SevadarStatus.CLOSED
    )
    _sevadar(session, centre.id, "Asha", "Singh", mobile="0400 000 001")
    other_centre = Centre(name="Other", code="OTHER-1", state="VIC", timezone="Australia/Melbourne")
    session.add(other_centre)
    session.commit()
    away = _sevadar(session, other_centre.id, "Rajesh", "Kumari", mobile="0411 222 333")

    by_name = search_sevadars(session, q="rajes kum").items
    by_mobile = search_sevadars(session, q="+61 411 222 333").items
    nothing = search_sevadars(session, q="zzz").items

    assert [c.target_id for c in by_name] == [closed.id, away.id]
    assert [c.target_id for c in by_mobile] == [closed.id, away.id]
    assert by_name[0].status == SevadarStatus.CLOSED.value
    assert by_name[0].signals == []
    assert by_name[0].mobile == "0411 222 333"
    assert nothing == []


def test_match_person_matches_every_row_and_one_action_undoes_all(session: Session) -> None:
    centre, actor = _world(session)
    sevadar = _sevadar(session, centre.id)
    records = _upload(session, centre.id, actor, [_row(str(n), at=_day(n)) for n in range(4)])
    [group] = _people(session, centre.id)

    result = match_person(
        session,
        centre_id=centre.id,
        person_key=group.person_key,
        target_id=sevadar.id,
        rows=[RowRef(ref.record_id, ref.row_version) for ref in group.rows],
        actor_id=actor,
    )
    session.commit()

    assert result.matched == 4
    action = session.get(AttendanceImportAction, result.action_id)
    assert action is not None and action.kind == "MATCH_PERSON"
    assert _people(session, centre.id) == []
    assert result.action_id is not None
    undone = undo_action(session, action_id=result.action_id, actor_id=actor)
    session.commit()
    assert undone.undone == 4
    assert all(
        _fresh(session, record).state == IntakeRecordState.SUGGESTIONS_READY for record in records
    )
    assert len(_people(session, centre.id)) == 1


def test_match_person_refuses_rows_of_another_person(session: Session) -> None:
    centre, actor = _world(session)
    sevadar = _sevadar(session, centre.id)
    mine, other = _upload(
        session,
        centre.id,
        actor,
        [_row("1"), _row("2", first="Ravi", last="Bedi", mobile="0400 000 009")],
    )

    result = match_person(
        session,
        centre_id=centre.id,
        person_key=mine.person_key or "",
        target_id=sevadar.id,
        rows=[RowRef(mine.id, mine.row_version), RowRef(other.id, other.row_version)],
        actor_id=actor,
    )
    session.commit()

    assert result.matched == 1
    assert [(s.record_id, s.reason) for s in result.skipped] == [(other.id, "not_in_person")]
    assert _fresh(session, other).state != IntakeRecordState.PUBLISHED


def test_accept_clear_unavailable_until_threshold_set(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(matcher, "BULK_ACCEPT_MIN_SCORE", None)
    monkeypatch.setattr(matcher, "BULK_ACCEPT_MARGIN", None)
    centre, actor = _world(session)
    _sevadar(session, centre.id)
    _upload(session, centre.id, actor, [_row("1")])

    with pytest.raises(HTTPException) as refused:
        preview_accept_clear(session, centre_id=centre.id)

    assert refused.value.status_code == 409
    assert refused.value.detail == UNAVAILABLE


def test_accept_clear_previews_and_matches_clear_people(session: Session, threshold: None) -> None:
    centre, actor = _world(session)
    sevadar = _sevadar(session, centre.id)
    _sevadar(session, centre.id, "Ravi", "Bedi", mobile="0400 000 003")
    _upload(
        session,
        centre.id,
        actor,
        [
            *[_row(str(n), at=_day(n)) for n in range(3)],
            _row("9", first="Ravi", last="Bedi", mobile="0411 111 111"),
        ],
    )

    items = preview_accept_clear(session, centre_id=centre.id)
    result = apply_accept_clear(session, centre_id=centre.id, items=items, actor_id=actor)
    session.commit()

    assert [(i.target_id, len(i.rows), i.display_name) for i in items] == [
        (sevadar.id, 3, "Asha Singh")
    ]
    assert result.matched == 3
    action = session.get(AttendanceImportAction, result.action_id)
    assert action is not None and action.kind == "BULK_ACCEPT"
    assert [g.first_name for g in _people(session, centre.id)] == ["Ravi"]


def test_accept_clear_lists_the_largest_people_first(session: Session, threshold: None) -> None:
    centre, actor = _world(session)
    _sevadar(session, centre.id, "Asha", "Singh", mobile="0400 000 001")
    _sevadar(session, centre.id, "Meera", "Kaur", mobile="0400 000 002")
    _upload(
        session,
        centre.id,
        actor,
        [
            _row("1", first="Asha", last="Singh", mobile="0400 000 001", at=_day(9)),
            *[
                _row(f"2{n}", first="Meera", last="Kaur", mobile="0400 000 002", at=_day(n))
                for n in range(3)
            ],
        ],
    )

    items = preview_accept_clear(session, centre_id=centre.id)

    assert [(i.first_name, len(i.rows)) for i in items] == [("Meera", 3), ("Asha", 1)]


def test_accept_clear_skips_item_whose_top_candidate_changed(
    session: Session, threshold: None
) -> None:
    centre, actor = _world(session)
    weak = _sevadar(session, centre.id, "Asha", "Sing", mobile="0400 000 001")
    records = _upload(session, centre.id, actor, [_row("1"), _row("2", at=_day(1))])
    [item] = preview_accept_clear(session, centre_id=centre.id)
    assert item.target_id == weak.id
    better = _sevadar(session, centre.id, "Asha", "Singh", mobile="0400 000 001")
    matcher.run_matching(session, centre_id=centre.id, record_ids=None, actor_id=actor)
    session.commit()

    result = apply_accept_clear(session, centre_id=centre.id, items=[item], actor_id=actor)
    session.commit()

    assert result.matched == 0
    assert result.action_id is None
    assert sorted(s.reason for s in result.skipped) == ["not_clear", "not_clear"]
    assert all(_fresh(session, r).state != IntakeRecordState.PUBLISHED for r in records)
    [group] = _people(session, centre.id)
    assert group.candidates[0].target_id == better.id


def test_accept_clear_total_rows_capped_at_5000_is_whole_people(
    session: Session, threshold: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import attendance_import_bulk

    monkeypatch.setattr(attendance_import_bulk, "MAX_ACTION_ROWS", 3)
    centre, actor = _world(session)
    _sevadar(session, centre.id)
    _sevadar(session, centre.id, "Meera", "Kaur", mobile="0400 000 002")
    _upload(
        session,
        centre.id,
        actor,
        [
            *[_row(f"a{n}", at=_day(n)) for n in range(2)],
            *[
                _row(f"m{n}", first="Meera", last="Kaur", mobile="0400 000 002", at=_day(n))
                for n in range(2)
            ],
        ],
    )

    items = preview_accept_clear(session, centre_id=centre.id)

    assert len(items) == 1
    assert len(items[0].rows) == 2


def test_person_cap_constant() -> None:
    assert PERSON_CAP == 20_000


# --- routes -----------------------------------------------------------------------------------


@pytest.mark.authorisation_unit
def test_bulk_assign_cap_5000(authz_client, session: Session) -> None:
    centre, actor = _world(session)
    sevadar = _sevadar(session, centre.id)
    authz_client.set_user(session.get(User, actor))
    rows = [{"record_id": f"r{n}", "row_version": 1} for n in range(5001)]

    response = authz_client.post(
        f"{API}/attendance-intake/bulk/assign",
        json={"target_id": sevadar.id, "rows": rows, "reason": "x"},
    )

    assert response.status_code == 422
    text = json.dumps(response.json())
    assert "5,000" in text
    assert "Nothing was changed" in text


@pytest.mark.authorisation_unit
def test_bulk_routes_work_end_to_end_with_their_kinds(
    authz_client, session: Session, threshold: None
) -> None:
    centre, actor = _world(session)
    sevadar = _sevadar(session, centre.id)
    first, second, third, fourth = _upload(
        session,
        centre.id,
        actor,
        [_row(str(n), at=_day(n)) for n in range(4)],
    )
    authz_client.set_user(session.get(User, actor))
    url = f"{API}/attendance-intake"

    summary = authz_client.get(f"{url}/summary")
    assert summary.status_code == 200
    assert summary.json()["review_people"] == 1
    people = authz_client.get(f"{url}/people", params={"view": "review", "limit": 5})
    assert people.status_code == 200
    assert people.json()["total"] == 1
    found = authz_client.get(f"{url}/sevadar-search", params={"q": "Asha"})
    assert [item["target_id"] for item in found.json()["items"]] == [sevadar.id]

    tag = authz_client.post(
        f"{url}/bulk/tag",
        json={"record_ids": [first.id], "likely_contractor": True},
    )
    assert tag.status_code == 200 and tag.json()["tagged"] == 1
    delete = authz_client.post(
        f"{url}/bulk/delete",
        json={
            "rows": [{"record_id": second.id, "row_version": _fresh(session, second).row_version}],
            "reason_code": "VISITOR",
        },
    )
    assert delete.status_code == 200 and delete.json()["deleted"] == 1
    assign = authz_client.post(
        f"{url}/bulk/assign",
        json={
            "target_id": sevadar.id,
            "rows": [{"record_id": third.id, "row_version": _fresh(session, third).row_version}],
            "reason": "Checked",
        },
    )
    assert assign.status_code == 200 and assign.json()["matched"] == 1
    preview = authz_client.post(f"{url}/bulk/accept-clear/preview")
    assert preview.status_code == 200, preview.text
    items = preview.json()
    assert [len(item["rows"]) for item in items] == [1]
    apply = authz_client.post(f"{url}/bulk/accept-clear/apply", json={"items": items})
    assert apply.status_code == 200, apply.text
    assert apply.json()["matched"] == 1

    kinds = session.exec(
        select(AttendanceImportAction.kind).where(AttendanceImportAction.centre_id == centre.id)
    ).all()
    assert sorted(kinds) == ["BULK_ACCEPT", "BULK_ASSIGN", "BULK_DELETE", "BULK_TAG"]
    assert _fresh(session, fourth).state == IntakeRecordState.PUBLISHED


@pytest.mark.authorisation_unit
def test_bulk_delete_needs_delete_and_bulk_permissions(authz_client, session: Session) -> None:
    centre, actor = _world(session)
    [record] = _upload(session, centre.id, actor, [_row("1")])
    base = {"attendance_import.read"}
    bulk_only = _route_user(session, "people-bulk", base | {"attendance_import.bulk"}, centre.id)
    delete_only = _route_user(
        session, "people-delete", base | {"attendance_import.delete"}, centre.id
    )
    both = _route_user(
        session,
        "people-both",
        base | {"attendance_import.bulk", "attendance_import.delete"},
        centre.id,
    )
    url = f"{API}/attendance-intake/bulk/delete"
    body = {
        "rows": [{"record_id": record.id, "row_version": record.row_version}],
        "reason_code": "VISITOR",
    }

    authz_client.set_user(bulk_only)
    assert authz_client.post(url, json=body).status_code == 403
    authz_client.set_user(delete_only)
    assert authz_client.post(url, json=body).status_code == 403
    authz_client.set_user(both)
    response = authz_client.post(url, json=body)

    assert response.status_code == 200, response.text
    assert response.json()["deleted"] == 1
    action = session.get(AttendanceImportAction, response.json()["action_id"])
    assert action is not None and action.kind == "BULK_DELETE"


@pytest.mark.authorisation_unit
def test_people_routes_need_their_permissions(authz_client, session: Session) -> None:
    centre, _ = _world(session)
    nothing = _route_user(session, "people-none", {"attendance_import.upload"}, centre.id)
    reader = _route_user(session, "people-read", {"attendance_import.read"}, centre.id)
    url = f"{API}/attendance-intake"
    params: dict[str, str] = {}

    authz_client.set_user(nothing)
    assert authz_client.get(f"{url}/summary", params=params).status_code == 403
    assert authz_client.get(f"{url}/people", params={**params, "view": "review"}).status_code == 403
    authz_client.set_user(reader)
    assert authz_client.get(f"{url}/summary", params=params).status_code == 200
    body = {
        **params,
        "person_key": "k",
        "target_id": "t",
        "rows": [{"record_id": "r", "row_version": 1}],
    }
    assert authz_client.post(f"{url}/people/match", json=body).status_code == 403
    assert authz_client.post(f"{url}/bulk/accept-clear/preview", json=params).status_code == 403
    assert (
        authz_client.post(
            f"{url}/bulk/tag", json={**params, "record_ids": ["r"], "likely_contractor": True}
        ).status_code
        == 403
    )


SEARCH_REFUSED = (
    "Search for a sevadar cannot be completed because your role cannot match imported "
    "check-ins or use bulk actions. Ask a national administrator to give you one of those "
    "permissions."
)
GUIDED_REFUSED = (
    "Show the people to review cannot be completed because your role cannot match or delete "
    "imported check-ins. Ask a national administrator to give you one of those permissions."
)


@pytest.mark.authorisation_unit
def test_contact_reads_need_an_operator_permission_on_the_database_centre(
    authz_client, session: Session
) -> None:
    centre, _ = _world(session)
    _sevadar(session, centre.id)
    other = Centre(name="Other Centre", code="OTH-CONTACT", state="VIC")
    session.add(other)
    session.commit()
    base = {"attendance_import.read"}
    users = {
        name: _route_user(session, f"contact-{name}", base | extra, centre.id)
        for name, extra in (
            ("reader", set()),
            ("match", {"attendance_import.match"}),
            ("bulk", {"attendance_import.bulk"}),
            ("delete", {"attendance_import.delete"}),
        )
    }
    elsewhere = _route_user(
        session, "contact-elsewhere", base | {"attendance_import.match"}, other.id
    )
    url = f"{API}/attendance-intake"

    def read(user: User) -> tuple[int, int]:
        authz_client.set_user(user)
        search = authz_client.get(f"{url}/sevadar-search", params={"q": "Asha"})
        guided = authz_client.get(f"{url}/people", params={"view": "review"})
        return search.status_code, guided.status_code

    authz_client.set_user(users["reader"])
    search = authz_client.get(f"{url}/sevadar-search", params={"q": "Asha"})
    guided = authz_client.get(f"{url}/people", params={"view": "review"})
    assert (search.status_code, search.json()["detail"]) == (403, SEARCH_REFUSED)
    assert (guided.status_code, guided.json()["detail"]) == (403, GUIDED_REFUSED)
    assert read(users["match"]) == (200, 200)
    assert read(users["bulk"]) == (200, 403)
    assert read(users["delete"]) == (403, 200)
    assert read(elsewhere) == (403, 403)


@pytest.mark.authorisation_unit
def test_records_filters_by_person_and_tag(authz_client, session: Session) -> None:
    centre, actor = _world(session)
    records = _upload(
        session,
        centre.id,
        actor,
        [
            _row("1", at=_day(0), visitor="Member"),
            _row("2", at=_day(10), visitor="Member"),
            _row(
                "3", first="Ravi", last="Bedi", mobile="0400 000 009", at=_day(5), visitor="Guest"
            ),
        ],
    )
    asha, asha_later, ravi = records
    set_tag(
        session,
        centre_id=centre.id,
        record_ids=[ravi.id],
        likely_contractor=True,
        actor_id=actor,
    )
    session.commit()
    authz_client.set_user(session.get(User, actor))

    def ids(**params: str) -> set[str]:
        response = authz_client.get(f"{API}/attendance-intake/records", params=params)
        assert response.status_code == 200, response.text
        return {item["id"] for item in response.json()}

    assert ids(person_key=asha.person_key or "") == {asha.id, asha_later.id}
    assert ids(likely_contractor="hide") == {asha.id, asha_later.id}
    assert ids(likely_contractor="only") == {ravi.id}
    assert ids(likely_contractor="all") == {asha.id, asha_later.id, ravi.id}
    assert ids() == {asha.id, asha_later.id, ravi.id}
    assert ids(visitor_status="guest") == {ravi.id}
    assert ids(event_from=_day(4).isoformat(), event_to=_day(6).isoformat()) == {ravi.id}
    assert ids(state="PUBLISHED") == set()
    assert ids(state="SUGGESTIONS_READY") | ids(state="UNMATCHED") == {
        asha.id,
        asha_later.id,
        ravi.id,
    }


# --- review fixes -----------------------------------------------------------------------------


def _action_count(session: Session, centre_id: str) -> int:
    return len(
        session.exec(
            select(AttendanceImportAction.id).where(AttendanceImportAction.centre_id == centre_id)
        ).all()
    )


@pytest.mark.authorisation_unit
def test_missing_target_writes_no_action(authz_client, session: Session) -> None:
    centre, actor = _world(session)
    missing = new_uuid()
    [record] = _upload(session, centre.id, actor, [_row("1")])
    ref = RowRef(record.id, record.row_version)

    direct = match_records(
        session, centre_id=centre.id, target_id=missing, rows=[ref], actor_id=actor, kind="MATCH"
    )
    person = match_person(
        session,
        centre_id=centre.id,
        person_key=record.person_key or "",
        target_id=missing,
        rows=[ref],
        actor_id=actor,
    )
    authz_client.set_user(session.get(User, actor))
    response = authz_client.post(
        f"{API}/attendance-intake/bulk/assign",
        json={
            "target_id": missing,
            "rows": [{"record_id": record.id, "row_version": record.row_version}],
        },
    )

    for result in (direct, person, ActionResult(**response.json())):
        assert result.action_id is None
        assert [(s.record_id, s.reason) for s in result.skipped] == [
            (record.id, "target_not_found")
        ]
    assert _action_count(session, centre.id) == 0


def test_accept_clear_leaves_tagged_rows_in_queue(session: Session, threshold: None) -> None:
    centre, actor = _world(session)
    sevadar = _sevadar(session, centre.id)
    records = _upload(session, centre.id, actor, [_row(str(n), at=_day(n)) for n in range(3)])
    set_tag(
        session,
        centre_id=centre.id,
        record_ids=[records[0].id],
        likely_contractor=True,
        actor_id=actor,
    )
    session.commit()

    [item] = preview_accept_clear(session, centre_id=centre.id)
    assert {row.record_id for row in item.rows} == {records[1].id, records[2].id}
    # A row tagged after the preview is left alone at apply.
    set_tag(
        session,
        centre_id=centre.id,
        record_ids=[records[1].id],
        likely_contractor=True,
        actor_id=actor,
    )
    session.commit()
    result = apply_accept_clear(session, centre_id=centre.id, items=[item], actor_id=actor)
    session.commit()

    assert result.matched == 1
    assert [(s.record_id, s.reason) for s in result.skipped] == [(records[1].id, "not_clear")]
    assert _fresh(session, records[2]).state == IntakeRecordState.PUBLISHED
    assert _fresh(session, records[0]).state != IntakeRecordState.PUBLISHED
    assert _fresh(session, records[1]).state != IntakeRecordState.PUBLISHED
    assert sevadar.id


def test_person_cap_sets_truncated(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import attendance_import_people as people_module

    monkeypatch.setattr(people_module, "PERSON_CAP", 2)
    centre, actor = _world(session)
    _upload(
        session,
        centre.id,
        actor,
        [_row(str(n), first=f"P{n}", mobile=f"0400 000 10{n}") for n in range(3)],
    )

    page = list_people(session, centre_id=centre.id, view="review")
    summary = import_summary(session, centre_id=centre.id)

    assert (page.total, page.truncated) == (2, True)
    assert summary.truncated is True
    monkeypatch.setattr(people_module, "PERSON_CAP", 3)
    assert list_people(session, centre_id=centre.id, view="review").truncated is False


def test_sevadar_search_sorts_by_name_before_the_limit(session: Session) -> None:
    centre, _ = _world(session)
    for name in ("Zara", "Anna", "Mina"):
        _sevadar(session, centre.id, name, "Kaur", mobile=None)

    found = search_sevadars(session, q="kaur", limit=2).items

    assert [c.display_name for c in found] == ["Anna Kaur", "Mina Kaur"]


def test_sevadar_search_says_when_more_than_the_limit_matched(session: Session) -> None:
    centre, _ = _world(session)
    for number in range(21):
        _sevadar(session, centre.id, f"Name{number:02d}", "Bhatia", mobile=None)

    over = search_sevadars(session, q="bhatia")

    assert (len(over.items), over.more) == (20, True)
    assert over.items[0].display_name == "Name00 Bhatia"
    assert over.items[-1].display_name == "Name19 Bhatia"


def test_sevadar_search_says_nothing_more_at_exactly_the_limit(session: Session) -> None:
    centre, _ = _world(session)
    for number in range(20):
        _sevadar(session, centre.id, f"Name{number:02d}", "Bhatia", mobile=None)

    exact = search_sevadars(session, q="bhatia")

    assert (len(exact.items), exact.more) == (20, False)
    assert search_sevadars(session, q="zzz").more is False


def test_candidate_of_missing_sevadar_does_not_make_person_clear(session: Session) -> None:
    centre, actor = _world(session)
    sevadar = _sevadar(session, centre.id)
    _upload(session, centre.id, actor, [_row("1")])
    from sqlalchemy import update

    from app.models.attendance_reconciliation import AttendanceMatchCandidate

    session.execute(update(AttendanceMatchCandidate).values(target_id="00000000-gone"))
    session.commit()

    [group] = _people(session, centre.id)

    assert group.candidates == []
    assert group.clear is False
    assert sevadar.id


# --- people table -----------------------------------------------------------------------------


def _table(session: Session, centre_id: str, limit: int = 50, offset: int = 0, **filters):
    return people_table(
        session,
        centre_id=centre_id,
        filters=PeopleFilters(**filters),
        limit=limit,
        offset=offset,
    )


def _six_check_ins(session: Session):
    """One person, six check-ins: 3 matched to the sevadar, 1 in review, 1 recorded, 1 deleted."""
    centre, actor = _world(session)
    sevadar = _sevadar(session, centre.id)
    records = _upload(session, centre.id, actor, [_row(str(n), at=_day(n)) for n in range(6)])
    by_ref = {record.source_row_reference: record for record in records}
    match_records(
        session,
        centre_id=centre.id,
        target_id=sevadar.id,
        rows=[RowRef(by_ref[n].id, by_ref[n].row_version) for n in ("0", "1", "2")],
        actor_id=actor,
        kind="MATCH",
    )
    _attendance(session, sevadar, centre.id, _day(4))
    match_records(
        session,
        centre_id=centre.id,
        target_id=sevadar.id,
        rows=[RowRef(by_ref["4"].id, _fresh(session, by_ref["4"]).row_version)],
        actor_id=actor,
        kind="MATCH",
    )
    delete_records(
        session,
        centre_id=centre.id,
        rows=[RowRef(by_ref["5"].id, by_ref["5"].row_version)],
        actor_id=actor,
        reason_code="TEST_OR_JUNK",
        reason_text=None,
    )
    session.commit()
    return centre, actor, sevadar, by_ref


def test_people_table_groups_by_person_with_state_counts(session: Session) -> None:
    centre, _, sevadar, _ = _six_check_ins(session)

    page = _table(session, centre.id)

    assert (page.total, page.truncated) == (1, False)
    [item] = page.items
    assert item.row_count == 6
    assert [(m.target_id, m.display_name, m.count) for m in item.matched] == [
        (sevadar.id, "Asha Singh", 3)
    ]
    assert (item.review_count, item.already_count, item.deleted_count) == (1, 1, 1)
    assert (item.invalid_count, item.contractor_count) == (0, 0)
    assert len(item.rows) == 6
    assert (item.first_name, item.last_name) == ("Asha", "Singh")
    assert (item.first_event_time, item.last_event_time) == (_day(0), _day(5))


def test_people_table_filters_choose_check_ins(session: Session) -> None:
    centre, _, _, _ = _six_check_ins(session)

    ranged = _table(session, centre.id, event_from=_day(2), event_to=_day(3)).items
    review = _table(session, centre.id, status="review").items
    invalid = _table(session, centre.id, status="invalid")

    [item] = ranged
    assert item.row_count == 2 and len(item.rows) == 2
    assert (item.first_event_time, item.last_event_time) == (_day(2), _day(3))
    assert (item.review_count, [m.count for m in item.matched]) == (1, [1])
    assert [(i.row_count, i.review_count) for i in review] == [(1, 1)]
    assert (invalid.items, invalid.total) == ([], 0)


def test_people_table_likely_contractor_filter_chooses_people(session: Session) -> None:
    centre, actor = _world(session)
    records = _upload(
        session,
        centre.id,
        actor,
        [
            _row("1", first="Tom", last="Courier", mobile="0499 000 009"),
            _row("2", first="Mixed", last="Person", mobile="0433 000 222"),
            _row("3", first="Mixed", last="Person", mobile="0433 000 222", at=_day(1)),
        ],
    )
    by_ref = {record.source_row_reference: record for record in records}
    set_tag(
        session,
        centre_id=centre.id,
        record_ids=[by_ref["1"].id, by_ref["2"].id],
        likely_contractor=True,
        actor_id=actor,
    )
    session.commit()

    def names(mode: str) -> list[str | None]:
        return [i.first_name for i in _table(session, centre.id, likely_contractor=mode).items]

    assert names("hide") == ["Mixed"]
    assert names("only") == ["Tom"]
    assert sorted(names("all"), key=str) == ["Mixed", "Tom"]
    [mixed] = _table(session, centre.id).items
    assert (mixed.review_count, mixed.contractor_count) == (1, 1)


def test_people_table_search_name_and_mobile(session: Session) -> None:
    centre, actor = _world(session)
    records = _upload(
        session,
        centre.id,
        actor,
        [
            _row("1", first="Raj", last="Kumar", mobile="0412 345 679"),
            _row("2", first="Meera", last="Kaur", mobile="0455 111 222"),
            _row("3", first="Ravi", last="Bedi", mobile="0466 777 888"),
        ],
    )
    by_ref = {record.source_row_reference: record for record in records}
    record = by_ref["2"]
    record.corrected_mobile = "0477 888 999"
    record.corrected_last_name = "Gill"
    session.add(record)
    session.commit()

    def found(term: str) -> list[str | None]:
        return [i.first_name for i in _table(session, centre.id, search=term).items]

    assert found("RAJ") == ["Raj"]
    assert found("0412 345") == ["Raj"]
    assert found("0477 888") == ["Meera"]
    assert found("gill") == ["Meera"]
    assert found("412") == []
    assert found("zzz") == []


def test_people_table_order_and_paging(session: Session) -> None:
    centre, actor = _world(session)
    rows = [
        _row(f"b{n}", first="Bea", last="Bell", mobile="0411 000 002", at=_day(n)) for n in (0, 1)
    ]
    rows += [
        _row(f"a{n}", first="Abe", last="Able", mobile="0411 000 001", at=_day(n)) for n in (0, 1)
    ]
    rows += [
        _row(f"c{n}", first="Cal", last="Cole", mobile="0411 000 003", at=_day(n))
        for n in (0, 1, 2)
    ]
    rows.append(_row("d", first="Dot", last="Day", mobile="0411 000 004"))
    _upload(session, centre.id, actor, rows)

    everyone = [i.first_name for i in _table(session, centre.id).items]
    first = _table(session, centre.id, limit=2, offset=0)
    second = _table(session, centre.id, limit=2, offset=2)

    assert everyone == ["Cal", "Abe", "Bea", "Dot"]
    assert [i.first_name for i in first.items] == ["Cal", "Abe"]
    assert [i.first_name for i in second.items] == ["Bea", "Dot"]
    assert (first.total, second.total) == (4, 4)


def _sort_world(session: Session) -> str:
    """Abe: days 0-1. Bea: day 3. Cal: days 0-2. Dot: day 2. Eve: one check-in with no time."""
    centre, actor = _world(session)
    people = {
        "Abe Able": (0, 1),
        "Bea Bell": (3,),
        "Cal Cole": (0, 1, 2),
        "Dot Day": (2,),
    }
    rows = [
        _row(
            f"{name}{n}",
            first=name.split()[0],
            last=name.split()[1],
            mobile=f"0411 000 00{i}",
            at=_day(n),
        )
        for i, (name, days) in enumerate(people.items())
        for n in days
    ]
    undated = _row("eve", first="Eve", last="Eden", mobile="0411 000 009")
    undated.event_time = None
    _upload(session, centre.id, actor, [*rows, undated])
    return centre.id


def test_people_table_sorts_by_count_and_date(session: Session) -> None:
    centre_id = _sort_world(session)

    def names(**filters) -> list[str | None]:
        return [i.first_name for i in _table(session, centre_id, **filters).items]

    assert names() == ["Cal", "Abe", "Bea", "Dot", "Eve"]
    assert names(sort="most") == ["Cal", "Abe", "Bea", "Dot", "Eve"]
    assert names(sort="fewest") == ["Bea", "Dot", "Eve", "Abe", "Cal"]
    assert names(sort="recent") == ["Bea", "Cal", "Dot", "Abe", "Eve"]
    assert names(sort="oldest") == ["Abe", "Cal", "Dot", "Bea", "Eve"]


def test_people_table_sort_uses_the_check_ins_in_the_period(session: Session) -> None:
    centre_id = _sort_world(session)

    def names(**filters) -> list[str | None]:
        return [i.first_name for i in _table(session, centre_id, **filters).items]

    # From day 2, Cal has one check-in, so he sorts with the other single check-ins.
    assert names(sort="fewest", event_from=_day(2)) == ["Bea", "Cal", "Dot"]
    # Up to day 1, Abe and Cal both end on day 1, so the last name decides.
    assert names(sort="recent", event_to=_day(1)) == ["Abe", "Cal"]


@pytest.mark.authorisation_unit
def test_people_table_route_takes_a_sort_and_refuses_an_unknown_one(
    authz_client, session: Session
) -> None:
    centre_id = _sort_world(session)
    reader = _route_user(session, "table-sort-reader", {"attendance_import.read"}, centre_id)
    authz_client.set_user(reader)
    url = f"{API}/attendance-intake/people-table"

    sorted_ = authz_client.get(url, params={"sort": "oldest"})
    unknown = authz_client.get(url, params={"sort": "name"})

    assert sorted_.status_code == 200, sorted_.text
    assert [i["first_name"] for i in sorted_.json()["items"]][:2] == ["Abe", "Cal"]
    assert unknown.status_code == 422


@pytest.mark.authorisation_unit
def test_people_table_needs_import_read(authz_client, session: Session) -> None:
    centre, _ = _world(session)
    url = f"{API}/attendance-intake/people-table"
    for role in (Role.COORDINATOR, Role.NATIONAL_VIEWER):
        user = User(username=f"table-{role.value}", email=f"table-{role.value}@example.invalid")
        session.add(user)
        session.commit()
        role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).one()
        scope = None if role == Role.NATIONAL_VIEWER else centre.id
        session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=scope))
        session.commit()
        authz_client.set_user(user)
        assert authz_client.get(url).status_code == 403


@pytest.mark.authorisation_unit
def test_people_table_names_without_sevadar_read(authz_client, session: Session) -> None:
    centre, _, sevadar, _ = _six_check_ins(session)
    reader = _route_user(session, "table-reader", {"attendance_import.read"}, centre.id)
    authz_client.set_user(reader)

    response = authz_client.get(f"{API}/attendance-intake/people-table")

    assert response.status_code == 200, response.text
    [item] = response.json()["items"]
    assert [(m["target_id"], m["display_name"], m["count"]) for m in item["matched"]] == [
        (sevadar.id, "Asha Singh", 3)
    ]


def test_import_summary_people_profiles_files(session: Session) -> None:
    centre, actor = _world(session)
    one = _sevadar(session, centre.id, "Asha", "Singh", mobile="0400 000 001")
    two = _sevadar(session, centre.id, "Ravi", "Bedi", mobile="0400 000 003")
    first = _upload(
        session,
        centre.id,
        actor,
        [
            _row("1"),
            _row("2", at=_day(1)),
            _row("3", first="Ravi", last="Bedi", mobile="0400 000 003"),
        ],
    )
    second = _upload(
        session,
        centre.id,
        actor,
        [_row("4", first="Neha", last="Grewal", mobile="0433 000 111", at=_day(3))],
    )
    by_ref = {record.source_row_reference: record for record in [*first, *second]}
    for ref, sevadar in (("1", one), ("3", two)):
        match_records(
            session,
            centre_id=centre.id,
            target_id=sevadar.id,
            rows=[RowRef(by_ref[ref].id, by_ref[ref].row_version)],
            actor_id=actor,
            kind="MATCH",
        )
    three = _sevadar(session, centre.id, "Meera", "Kaur", mobile="0400 000 005")

    def match_then_undo(ref: str, target_id: str) -> None:
        done = match_records(
            session,
            centre_id=centre.id,
            target_id=target_id,
            rows=[RowRef(by_ref[ref].id, _fresh(session, by_ref[ref]).row_version)],
            actor_id=actor,
            kind="MATCH",
        )
        assert done.action_id is not None
        undo_action(session, action_id=done.action_id, actor_id=actor)

    # Row 2 leaves PUBLISHED; row 4 stays PUBLISHED through a rematch, keeping a REVERSED link.
    match_then_undo("2", three.id)
    match_then_undo("4", three.id)
    match_records(
        session,
        centre_id=centre.id,
        target_id=two.id,
        rows=[RowRef(by_ref["4"].id, _fresh(session, by_ref["4"]).row_version)],
        actor_id=actor,
        kind="MATCH",
    )
    assert _fresh(session, by_ref["4"]).state == IntakeRecordState.PUBLISHED
    session.commit()

    summary = import_summary(session, centre_id=centre.id)

    assert (summary.batch_count, summary.people, summary.total_rows) == (2, 3, 4)
    assert summary.matched_profiles == 2


def test_people_table_mobile_search_needs_four_digits_after_the_zero(session: Session) -> None:
    centre, actor = _world(session)
    _upload(
        session, centre.id, actor, [_row("1", first="Raj", last="Kumar", mobile="0412 345 679")]
    )

    def found(term: str) -> int:
        return len(_table(session, centre.id, search=term).items)

    assert found("04123") == 1
    assert found("0412") == 0


def test_people_table_batch_and_visitor_filters_choose_check_ins(session: Session) -> None:
    centre, actor = _world(session)
    first = _upload(
        session,
        centre.id,
        actor,
        [_row("1", at=_day(0), visitor="Visitor"), _row("2", at=_day(1), visitor="Contractor")],
    )
    second = _upload(
        session,
        centre.id,
        actor,
        [_row("3", at=_day(2), visitor="Visitor"), _row("4", at=_day(3), visitor="Visitor")],
    )

    by_batch = _table(session, centre.id, batch_id=first[0].batch_id).items
    by_visitor = _table(session, centre.id, visitor_status=" visitor ").items
    both = _table(session, centre.id, batch_id=second[0].batch_id, visitor_status="Contractor")

    [batch_item] = by_batch
    assert batch_item.row_count == 2
    assert {ref.record_id for ref in batch_item.rows} == {r.id for r in first}
    assert (batch_item.first_event_time, batch_item.last_event_time) == (_day(0), _day(1))
    [visitor_item] = by_visitor
    assert visitor_item.row_count == 3 and len(visitor_item.rows) == 3
    assert visitor_item.last_event_time == _day(3)
    assert (both.items, both.total) == ([], 0)


# --- reads for the list view and bulk review (Task 10) ----------------------------------------


def test_people_person_key_returns_that_person_in_any_view(session: Session) -> None:
    centre, actor = _world(session)
    records = _upload(
        session,
        centre.id,
        actor,
        [
            _row("1"),
            _row("2", first="Tom", last="Courier", mobile="0499 000 009"),
            _row("3", first="Tom", last="Courier", mobile="0499 000 009", at=_day(1)),
        ],
    )
    by_ref = {record.source_row_reference: record for record in records}
    set_tag(
        session,
        centre_id=centre.id,
        record_ids=[by_ref["2"].id, by_ref["3"].id],
        likely_contractor=True,
        actor_id=actor,
    )
    session.commit()
    tom = by_ref["2"].person_key or by_ref["2"].id

    found = list_people(session, centre_id=centre.id, view="review", person_key=tom)
    missing = list_people(session, centre_id=centre.id, view="review", person_key="no-such-key")

    assert (found.total, [g.first_name for g in found.items]) == (1, ["Tom"])
    assert found.items[0].tagged_count == 2 and len(found.items[0].rows) == 2
    assert (missing.total, missing.items) == (0, [])


def _dated_people(session: Session):
    """Waiting check-ins, no suggestions: Asha days 0 and 5, Simran day 3, Meera day 2,
    Neha day 1, Ravi day 0. Meera's day 4 check-in is matched and Neha's day 5 one is
    deleted. Tom, a likely contractor, waits on day 5."""
    centre, actor = _world(session)
    records = _upload(
        session,
        centre.id,
        actor,
        [
            _row("a0", at=_day(0)),
            _row("a5", at=_day(5)),
            _row("r0", first="Ravi", last="Bedi", mobile="0411 000 001", at=_day(0)),
            _row("n1", first="Neha", last="Grewal", mobile="0411 000 002", at=_day(1)),
            _row("n5", first="Neha", last="Grewal", mobile="0411 000 002", at=_day(5)),
            _row("s3", first="Simran", last="Lal", mobile="0411 000 003", at=_day(3)),
            _row("m2", first="Meera", last="Kaur", mobile="0411 000 004", at=_day(2)),
            _row("m4", first="Meera", last="Kaur", mobile="0411 000 004", at=_day(4)),
            _row(
                "t5",
                first="Tom",
                last="Hill",
                mobile="0411 000 005",
                at=_day(5),
                visitor="Contractor",
            ),
        ],
    )
    by_ref = {record.source_row_reference: record for record in records}
    deleted = by_ref["n5"]
    delete_records(
        session,
        centre_id=centre.id,
        rows=[RowRef(deleted.id, deleted.row_version)],
        actor_id=actor,
        reason_code="TEST_OR_JUNK",
        reason_text=None,
    )
    # Made after the upload, so no one has a suggestion.
    kiran = _sevadar(session, centre.id, "Kiran", "Gill", mobile="0499 000 009")
    matched = _fresh(session, by_ref["m4"])
    match_records(
        session,
        centre_id=centre.id,
        target_id=kiran.id,
        rows=[RowRef(matched.id, matched.row_version)],
        actor_id=actor,
        kind="MATCH",
    )
    session.commit()
    return centre, by_ref


def test_people_dates_keep_people_with_a_waiting_check_in_in_the_period(
    session: Session,
) -> None:
    centre, _ = _dated_people(session)

    def page(**dates):
        return list_people(session, centre_id=centre.id, view="review", limit=50, **dates)

    period = page(event_from=_day(4), event_to=_day(6))
    from_only = page(event_from=_day(1))
    to_only = page(event_to=_day(0))
    to_day_3 = page(event_to=_day(3))

    # Meera's only check-in in the period is matched, and Neha's is deleted.
    assert (period.total, _names(period.items)) == (1, ["Asha"])
    assert period.items[0].row_count == 2 and len(period.items[0].rows) == 2
    # The dates choose the people; the order stays newest waiting check-in first.
    assert _names(from_only.items) == ["Asha", "Simran", "Meera", "Neha"]
    assert _names(to_only.items) == ["Asha", "Ravi"]
    # Asha's day 5 check-in is after the period and still puts her first.
    assert _names(to_day_3.items) == ["Asha", "Simran", "Meera", "Neha", "Ravi"]


def test_people_dates_apply_to_the_likely_contractor_view(session: Session) -> None:
    centre, _ = _dated_people(session)

    in_period = list_people(
        session,
        centre_id=centre.id,
        view="contractor",
        limit=50,
        event_from=_day(4),
        event_to=_day(6),
    )
    before = list_people(
        session, centre_id=centre.id, view="contractor", limit=50, event_to=_day(3)
    )

    assert _names(in_period.items) == ["Tom"]
    assert (before.total, before.items) == (0, [])


def test_people_person_key_ignores_the_dates(session: Session) -> None:
    centre, by_ref = _dated_people(session)
    ravi = by_ref["r0"]

    found = list_people(
        session,
        centre_id=centre.id,
        view="review",
        person_key=ravi.person_key or ravi.id,
        event_from=_day(4),
        event_to=_day(6),
    )

    assert _names(found.items) == ["Ravi"]


@pytest.mark.authorisation_unit
def test_people_route_passes_the_check_in_dates(authz_client, session: Session) -> None:
    centre, _ = _dated_people(session)
    operator = _route_user(
        session,
        "people-dates-operator",
        {"attendance_import.read", "attendance_import.match"},
        centre.id,
    )
    authz_client.set_user(operator)

    response = authz_client.get(
        f"{API}/attendance-intake/people",
        params={"event_from": "2024-03-09T00:00:00", "event_to": "2024-03-11T00:00:00"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["total"], [item["first_name"] for item in body["items"]]) == (1, ["Asha"])


@pytest.mark.authorisation_unit
def test_people_route_filters_by_person_key(authz_client, session: Session) -> None:
    centre, actor = _world(session)
    records = _upload(
        session,
        centre.id,
        actor,
        [_row("1"), _row("2", first="Ravi", last="Bedi", mobile="0400 000 009")],
    )
    ravi = next(record for record in records if record.raw_first_name == "Ravi")
    operator = _route_user(
        session,
        "people-key-operator",
        {"attendance_import.read", "attendance_import.match"},
        centre.id,
    )
    authz_client.set_user(operator)

    response = authz_client.get(
        f"{API}/attendance-intake/people",
        params={"person_key": ravi.person_key or ravi.id},
    )

    assert response.status_code == 200, response.text
    assert [item["first_name"] for item in response.json()["items"]] == ["Ravi"]


def test_accept_clear_preview_carries_typed_values(session: Session, threshold: None) -> None:
    centre, actor = _world(session)
    _sevadar(session, centre.id)
    _upload(session, centre.id, actor, [_row("1", first="Asha", last="Singh")])

    [item] = preview_accept_clear(session, centre_id=centre.id)

    assert (item.first_name, item.last_name, item.mobile) == ("Asha", "Singh", "0400 000 001")


def test_accept_clear_apply_body_without_typed_values_is_valid() -> None:
    item = AcceptClearItem.model_validate(
        {
            "person_key": "k",
            "target_id": "t",
            "display_name": "Asha Singh",
            "centre_name": "Melbourne",
            "rows": [{"record_id": "r", "row_version": 1}],
        }
    )

    assert (item.first_name, item.last_name, item.mobile) == (None, None, None)


def test_people_table_top_candidate_for_page_people_only(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    centre, actor, sevadar, _ = _six_check_ins(session)
    records = _upload(
        session,
        centre.id,
        actor,
        [
            _row("n1", first="Ravi", last="Bedi", mobile="0411 111 111"),
            _row("m1", first="Meera", last="Kaur", mobile="0422 222 222"),
        ],
    )
    other = _sevadar(session, centre.id, "Meera", "Kaur", mobile="0422 222 222")
    meera = next(record for record in records if record.raw_first_name == "Meera")
    match_records(
        session,
        centre_id=centre.id,
        target_id=other.id,
        rows=[RowRef(meera.id, _fresh(session, meera).row_version)],
        actor_id=actor,
        kind="MATCH",
    )
    session.commit()
    seen: list[list[str] | None] = []
    original = people_service._attach_candidates

    def spy(db: Session, centre_id: str, stats: dict, keys: list[str] | None) -> None:
        seen.append(None if keys is None else sorted(keys))
        original(db, centre_id, stats, keys)

    monkeypatch.setattr(people_service, "_attach_candidates", spy)

    page = _table(session, centre.id, likely_contractor="all", limit=2)
    tops = {item.first_name: item.top_candidate for item in page.items}

    assert [item.first_name for item in page.items] == ["Asha", "Ravi"]
    asha_top = tops["Asha"]
    assert asha_top is not None
    assert (asha_top.target_id, asha_top.display_name) == (sevadar.id, "Asha Singh")
    assert tops["Ravi"] is None
    assert seen == [sorted(item.person_key for item in page.items)]
    [meera_item] = _table(session, centre.id, likely_contractor="all", offset=2).items
    assert meera_item.first_name == "Meera" and meera_item.top_candidate is None


# --- earlier matches and human references -------------------------------------------------------


def _with_ref(session: Session, sevadar: Sevadar, centre_id: str, ref: str) -> Sevadar:
    create_external_alias(
        session,
        source_system="sims",
        namespace=ref.rsplit("-", 1)[0],
        identifier_type=IdentifierType.HUMAN_REF,
        entity_type="sevadar",
        external_id=ref,
        site_scope=centre_id,
        entity_uuid=sevadar.id,
    )
    session.commit()
    return sevadar


def test_person_group_lists_earlier_matches(session: Session) -> None:
    centre, actor = _world(session)
    asha = _with_ref(session, _sevadar(session, centre.id), centre.id, "SVD-ACT-000001")
    ravi = _sevadar(session, centre.id, "Ravi", "Bedi", mobile="0400 000 009")
    _with_ref(session, ravi, centre.id, "SVD-ACT-000002")
    records = _upload(
        session,
        centre.id,
        actor,
        [
            *[_row(str(n), at=_day(n)) for n in range(5)],
            _row("r1", first="Ravi", last="Bedi", mobile="0400 000 009", at=_day(1)),
            _row("r2", first="Ravi", last="Bedi", mobile="0400 000 009", at=_day(2)),
        ],
    )
    by_ref = {record.source_row_reference: record for record in records}

    def match(target: Sevadar, *refs: str) -> None:
        rows = [RowRef(by_ref[r].id, _fresh(session, by_ref[r]).row_version) for r in refs]
        match_records(
            session,
            centre_id=centre.id,
            target_id=target.id,
            rows=rows,
            actor_id=actor,
            kind="MATCH",
        )
        session.commit()

    match(asha, "0", "1", "2", "3")
    undo_records(
        session,
        centre_id=centre.id,
        rows=[RowRef(by_ref["3"].id, _fresh(session, by_ref["3"]).row_version)],
        actor_id=actor,
        reason="Wrong person",
    )
    session.commit()
    match(ravi, "r1")

    groups = {group.first_name: group for group in _people(session, centre.id)}

    assert groups["Asha"].row_count == 2
    [earlier] = groups["Asha"].earlier_matches
    assert (earlier.target_id, earlier.human_ref, earlier.display_name) == (
        asha.id,
        "SVD-ACT-000001",
        "Asha Singh",
    )
    assert (earlier.mobile, earlier.email, earlier.status, earlier.count) == (
        "0400 000 001",
        None,
        "Active",
        3,
    )
    [other] = groups["Ravi"].earlier_matches
    assert (other.target_id, other.human_ref, other.count) == (ravi.id, "SVD-ACT-000002", 1)


def test_earlier_matches_largest_first_at_most_five(session: Session) -> None:
    centre, actor = _world(session)
    sevadars = [_sevadar(session, centre.id, f"Asha{n}", "Singh") for n in range(6)]
    records = _upload(session, centre.id, actor, [_row(str(n), at=_day(n)) for n in range(22)])
    # Sevadar n gets n + 1 check-ins; the last check-in stays in the queue.
    start = 0
    for n, sevadar in enumerate(sevadars):
        chosen = records[start : start + n + 1]
        match_records(
            session,
            centre_id=centre.id,
            target_id=sevadar.id,
            rows=[RowRef(r.id, _fresh(session, r).row_version) for r in chosen],
            actor_id=actor,
            kind="MATCH",
        )
        start += n + 1
    session.commit()

    [group] = _people(session, centre.id)

    assert [(m.display_name, m.count) for m in group.earlier_matches] == [
        ("Asha5 Singh", 6),
        ("Asha4 Singh", 5),
        ("Asha3 Singh", 4),
        ("Asha2 Singh", 3),
        ("Asha1 Singh", 2),
    ]
    assert all(m.human_ref is None for m in group.earlier_matches)


def test_suggestions_and_search_carry_the_human_reference(session: Session) -> None:
    centre, actor = _world(session)
    first = _with_ref(session, _sevadar(session, centre.id), centre.id, "SVD-ACT-000011")
    second = _sevadar(session, centre.id, mobile="0400 000 077")
    _with_ref(session, second, centre.id, "SVD-ACT-000012")
    _upload(session, centre.id, actor, [_row("1")])

    [group] = _people(session, centre.id)
    found = search_sevadars(session, q="asha singh").items

    refs = {candidate.target_id: candidate.human_ref for candidate in group.candidates}
    assert refs[first.id] == "SVD-ACT-000011"
    assert {c.target_id: c.human_ref for c in found} == {
        first.id: "SVD-ACT-000011",
        second.id: "SVD-ACT-000012",
    }
    assert group.earlier_matches == []


def test_people_table_matched_to_carries_the_human_reference(session: Session) -> None:
    centre, actor = _world(session)
    sevadar = _with_ref(session, _sevadar(session, centre.id), centre.id, "SVD-ACT-000021")
    [record, _] = _upload(session, centre.id, actor, [_row("1"), _row("2", at=_day(1))])
    match_records(
        session,
        centre_id=centre.id,
        target_id=sevadar.id,
        rows=[RowRef(record.id, record.row_version)],
        actor_id=actor,
        kind="MATCH",
    )

    [item] = _table(session, centre.id).items

    assert [(m.target_id, m.human_ref) for m in item.matched] == [(sevadar.id, "SVD-ACT-000021")]


def test_accept_clear_preview_carries_the_human_reference(
    session: Session, threshold: None
) -> None:
    centre, actor = _world(session)
    sevadar = _with_ref(session, _sevadar(session, centre.id), centre.id, "SVD-ACT-000022")
    _upload(session, centre.id, actor, [_row("1", first="Asha", last="Singh")])

    [item] = preview_accept_clear(session, centre_id=centre.id)

    assert (item.target_id, item.human_ref) == (sevadar.id, "SVD-ACT-000022")


# --- sevadar photos on the guided card ----------------------------------------------------------

PHOTO_ID = "11111111-2222-4333-8444-555555555555"
THUMBNAIL = f"/api/v1/files/{PHOTO_ID}?variant=thumbnail"


def _photo_files(session: Session, photo_id: str, *, thumbnail: bool) -> None:
    if session.get(File, photo_id) is not None:
        return
    session.add(
        File(
            id=photo_id,
            entity_type="sevadar",
            entity_id=new_uuid(),
            document_type="profile_photo",
            storage_key=f"test/{photo_id}",
            content_type="image/jpeg",
        )
    )
    session.flush()
    if thumbnail:
        session.add(
            File(
                entity_type="sevadar",
                entity_id=new_uuid(),
                document_type="profile_photo",
                storage_key=f"test/{photo_id}-thumbnail",
                content_type="image/jpeg",
                variant="thumbnail",
                source_file_id=photo_id,
            )
        )
    session.commit()


def _with_photo(
    session: Session, sevadar: Sevadar, photo_id: str = PHOTO_ID, *, thumbnail: bool = True
) -> Sevadar:
    _photo_files(session, photo_id, thumbnail=thumbnail)
    sevadar.photo_file_id = photo_id
    session.add(sevadar)
    session.commit()
    return sevadar


def _earlier_world(session: Session) -> tuple[Centre, str, Sevadar, Sevadar]:
    centre, actor = _world(session)
    with_photo = _with_photo(session, _sevadar(session, centre.id, "Asha", "Singh"))
    plain = _sevadar(session, centre.id, "Asha", "Singh", mobile="0400 000 002")
    records = _upload(session, centre.id, actor, [_row("1"), _row("2", at=_day(1))])
    match_records(
        session,
        centre_id=centre.id,
        target_id=with_photo.id,
        rows=[RowRef(records[0].id, _fresh(session, records[0]).row_version)],
        actor_id=actor,
        kind="MATCH",
    )
    session.commit()
    return centre, actor, with_photo, plain


def _access(scoped: dict[str, set[str]] | None = None, national: set[str] | None = None):
    return EffectiveAccess(
        national_permissions=frozenset(national or set()),
        centre_permissions={key: frozenset(value) for key, value in (scoped or {}).items()},
        role_names=(),
        is_national=bool(national),
    )


def test_card_reads_carry_the_thumbnail_when_the_user_may_view_it(session: Session) -> None:
    centre, _, with_photo, plain = _earlier_world(session)
    access = _access({centre.id: {"sevadar.read"}})

    [group] = list_people(session, centre_id=centre.id, view="review", access=access).items
    by_id = {c.target_id: c.photo_url for c in group.candidates}

    assert by_id == {with_photo.id: THUMBNAIL, plain.id: None}
    assert [(e.target_id, e.photo_url) for e in group.earlier_matches] == [
        (with_photo.id, THUMBNAIL)
    ]
    found = search_sevadars(session, q="asha", access=access).items
    assert {c.target_id: c.photo_url for c in found} == {with_photo.id: THUMBNAIL, plain.id: None}


def test_card_reads_hide_the_thumbnail_without_permission_at_the_sevadar_centre(
    session: Session,
) -> None:
    centre, _, _, _ = _earlier_world(session)
    other = Centre(name="Other", code="OTHER-PHOTO", state="VIC", timezone="Australia/Melbourne")
    session.add(other)
    session.commit()

    for access in (None, _access(), _access({other.id: {"sevadar.read"}})):
        [group] = list_people(session, centre_id=centre.id, view="review", access=access).items
        assert {c.photo_url for c in group.candidates} == {None}
        assert [e.photo_url for e in group.earlier_matches] == [None]
        found = search_sevadars(session, q="asha", access=access).items
        assert {c.photo_url for c in found} == {None}


# --- sevadars of other centres held in this database ----------------------------------------------


def _other_centre(session: Session, name: str = "Sydney") -> Centre:
    other = Centre(
        name=name,
        code=f"OTH-{name[:3].upper()}",
        state="NSW",
        timezone="Australia/Sydney",
    )
    session.add(other)
    session.commit()
    return other


def test_interstate_sevadar_is_suggested_found_and_offered_as_earlier_match(
    session: Session,
) -> None:
    centre, actor = _world(session)
    sydney = _other_centre(session)
    local = _sevadar(session, centre.id, "Asha", "Singh", mobile="0400 000 002")
    away = _sevadar(session, sydney.id, "Asha", "Singh")
    records = _upload(session, centre.id, actor, [_row("1"), _row("2", at=_day(1))])

    [group] = _people(session, centre.id)

    assert group.candidates[0].target_id == away.id
    assert {c.target_id: c.centre_name for c in group.candidates} == {
        away.id: "Sydney",
        local.id: centre.name,
    }
    found = search_sevadars(session, q="asha").items
    assert {c.target_id: c.centre_name for c in found} == {away.id: "Sydney", local.id: centre.name}
    result = match_records(
        session,
        centre_id=centre.id,
        target_id=away.id,
        rows=[RowRef(records[0].id, _fresh(session, records[0]).row_version)],
        actor_id=actor,
        kind="MATCH",
    )
    session.commit()
    assert result.matched == 1
    [group] = _people(session, centre.id)
    assert [(e.target_id, e.centre_name) for e in group.earlier_matches] == [(away.id, "Sydney")]


def test_matching_an_interstate_sevadar_records_attendance_at_this_centre(
    session: Session,
) -> None:
    centre, actor = _world(session)
    away = _sevadar(session, _other_centre(session).id)
    [record] = _upload(session, centre.id, actor, [_row("1")])

    result = match_person(
        session,
        centre_id=centre.id,
        person_key=record.person_key or "",
        target_id=away.id,
        rows=[RowRef(record.id, record.row_version)],
        actor_id=actor,
    )
    session.commit()

    assert (result.matched, result.skipped) == (1, [])
    rows = session.exec(select(SevadarAttendance).where(SevadarAttendance.sevadar_id == away.id))
    assert [row.centre_id for row in rows] == [centre.id]


def test_accept_clear_matches_an_interstate_sevadar_and_names_the_home_centre(
    session: Session, threshold: None
) -> None:
    centre, actor = _world(session)
    away = _sevadar(session, _other_centre(session).id)
    local = _sevadar(session, centre.id, "Ravi", "Bedi", mobile="0400 000 003")
    _upload(
        session,
        centre.id,
        actor,
        [
            *[_row(str(n), at=_day(n)) for n in range(3)],
            *[
                _row(f"r{n}", at=_day(n), first="Ravi", last="Bedi", mobile="0400 000 003")
                for n in range(2)
            ],
        ],
    )

    items = preview_accept_clear(session, centre_id=centre.id)
    result = apply_accept_clear(session, centre_id=centre.id, items=items, actor_id=actor)

    assert {i.target_id: i.centre_name for i in items} == {away.id: "Sydney", local.id: centre.name}
    assert (result.matched, result.skipped) == (5, [])


def _placement(session: Session, sevadar: Sevadar, centre_id: str) -> None:
    session.add(
        SevadarOperationalPlacement(
            sevadar_id=sevadar.id,
            centre_id=centre_id,
            valid_from=utc_now() - timedelta(days=1),
        )
    )
    session.commit()


def test_interstate_photo_follows_the_file_route_rule(session: Session) -> None:
    centre, actor = _world(session)
    sydney = _other_centre(session)
    away = _with_photo(session, _sevadar(session, sydney.id, "Asha", "Singh"))
    placed = _with_photo(
        session, _sevadar(session, sydney.id, "Asha", "Singh", mobile="0400 000 009")
    )
    _placement(session, placed, centre.id)
    _upload(session, centre.id, actor, [_row("1")])

    def photos(access: EffectiveAccess | None) -> dict[str, str | None]:
        found = search_sevadars(session, q="asha", access=access).items
        return {c.target_id: c.photo_url for c in found}

    importer = {centre.id: {"attendance_import.read"}}
    assert photos(_access({**importer, sydney.id: {"sevadar.read"}})) == {
        away.id: THUMBNAIL,
        placed.id: THUMBNAIL,
    }
    assert photos(_access(importer)) == {away.id: None, placed.id: None}
    assert photos(_access({**importer, sydney.id: {"attendance.qr"}})) == {
        away.id: THUMBNAIL,
        placed.id: THUMBNAIL,
    }
    assert photos(_access({**importer, centre.id: {"attendance.qr"}})) == {
        away.id: None,
        placed.id: THUMBNAIL,
    }
    assert photos(_access({sydney.id: {"sevadar.read"}}, national=None)) == {
        away.id: THUMBNAIL,
        placed.id: THUMBNAIL,
    }


@pytest.mark.authorisation_unit
def test_card_routes_show_the_thumbnail_only_with_sevadar_read(
    authz_client, session: Session
) -> None:
    centre, _, with_photo, _ = _earlier_world(session)
    base = {"attendance_import.read", "attendance_import.match"}
    reader = _route_user(session, "photo-reader", base | {"sevadar.read"}, centre.id)
    importer = _route_user(session, "photo-importer", base, centre.id)
    url = f"{API}/attendance-intake"

    def photos(user: User) -> tuple[list, list, list]:
        authz_client.set_user(user)
        people = authz_client.get(f"{url}/people", params={"view": "review"}).json()["items"][0]
        found = authz_client.get(f"{url}/sevadar-search", params={"q": "asha"}).json()
        return (
            [c["photo_url"] for c in people["candidates"] if c["target_id"] == with_photo.id],
            [e["photo_url"] for e in people["earlier_matches"]],
            [c["photo_url"] for c in found["items"] if c["target_id"] == with_photo.id],
        )

    assert photos(reader) == ([THUMBNAIL], [THUMBNAIL], [THUMBNAIL])
    assert photos(importer) == ([None], [None], [None])


@pytest.mark.authorisation_unit
def test_card_route_shows_an_interstate_thumbnail_with_sevadar_read_at_the_home_centre(
    authz_client, session: Session
) -> None:
    centre, _ = _world(session)
    sydney = _other_centre(session)
    away = _with_photo(session, _sevadar(session, sydney.id, "Asha", "Singh"))
    importer = _route_user(
        session,
        "interstate-reader",
        {"attendance_import.read", "attendance_import.match"},
        centre.id,
    )
    home_role = RoleModel(name="custom-home-reader", label="home", owner_centre_id=sydney.id)
    session.add(home_role)
    session.commit()
    session.add(RolePermission(role_id=home_role.id, permission_id=permission_id("sevadar.read")))
    session.add(UserCentreRole(user_id=importer.id, role_id=home_role.id, centre_id=sydney.id))
    session.commit()
    authz_client.set_user(importer)

    found = authz_client.get(
        f"{API}/attendance-intake/sevadar-search", params={"q": "asha"}
    ).json()["items"]

    assert [(c["target_id"], c["photo_url"], c["centre_name"]) for c in found] == [
        (away.id, THUMBNAIL, "Sydney")
    ]


BARE_PHOTO_ID = "22222222-3333-4444-8555-666666666666"


def test_qr_only_viewers_get_a_photo_link_only_when_a_thumbnail_exists(session: Session) -> None:
    centre, actor = _world(session)
    sydney = _other_centre(session)
    made = _with_photo(session, _sevadar(session, sydney.id, "Asha", "Singh"))
    bare = _with_photo(
        session,
        _sevadar(session, sydney.id, "Asha", "Singh", mobile="0400 000 009"),
        BARE_PHOTO_ID,
        thumbnail=False,
    )
    _upload(session, centre.id, actor, [_row("1")])

    def photos(permission: str) -> dict[str, str | None]:
        access = _access({centre.id: {"attendance_import.read"}, sydney.id: {permission}})
        found = search_sevadars(session, q="asha", access=access).items
        return {c.target_id: c.photo_url for c in found}

    assert photos("attendance.qr") == {made.id: THUMBNAIL, bare.id: None}
    assert photos("sevadar.read") == {
        made.id: THUMBNAIL,
        bare.id: f"/api/v1/files/{BARE_PHOTO_ID}?variant=thumbnail",
    }


def test_profile_viewable_follows_sevadar_read_at_the_home_centre(session: Session) -> None:
    centre, actor = _world(session)
    sydney = _other_centre(session)
    local = _sevadar(session, centre.id, "Asha", "Singh", mobile="0400 000 002")
    away = _sevadar(session, sydney.id, "Asha", "Singh")
    records = _upload(session, centre.id, actor, [_row("1"), _row("2", at=_day(1))])
    match_records(
        session,
        centre_id=centre.id,
        target_id=away.id,
        rows=[RowRef(records[0].id, _fresh(session, records[0]).row_version)],
        actor_id=actor,
        kind="MATCH",
    )
    session.commit()
    importer = {centre.id: {"attendance_import.read"}}

    def flags(access: EffectiveAccess | None) -> list[dict[str, bool]]:
        [group] = list_people(session, centre_id=centre.id, view="review", access=access).items
        found = search_sevadars(session, q="asha", access=access).items
        return [
            {c.target_id: c.profile_viewable for c in group.candidates},
            {e.target_id: e.profile_viewable for e in group.earlier_matches},
            {c.target_id: c.profile_viewable for c in found},
        ]

    both = {local.id: True, away.id: True}
    assert flags(
        _access({**importer, centre.id: {"sevadar.read"}, sydney.id: {"sevadar.read"}})
    ) == [
        both,
        {away.id: True},
        both,
    ]
    assert flags(_access({**importer, centre.id: {"sevadar.read"}})) == [
        {local.id: True, away.id: False},
        {away.id: False},
        {local.id: True, away.id: False},
    ]
    assert flags(None) == [
        {local.id: False, away.id: False},
        {away.id: False},
        {local.id: False, away.id: False},
    ]


def test_interstate_twin_with_the_same_name_and_mobile_is_not_clear(
    session: Session, threshold: None
) -> None:
    centre, actor = _world(session)
    _sevadar(session, centre.id)
    _sevadar(session, _other_centre(session).id)
    _upload(session, centre.id, actor, [_row(str(n), at=_day(n)) for n in range(3)])

    [group] = _people(session, centre.id)

    assert len(group.candidates) == 2
    assert (group.clear, group.bulk_acceptable) == (False, False)
    assert preview_accept_clear(session, centre_id=centre.id) == []


def _make_stale(session: Session) -> None:
    for candidate in session.exec(select(AttendanceMatchCandidate)).all():
        candidate.algorithm_version = "import-match-v3"
        session.add(candidate)
    session.commit()


def test_candidates_stored_by_an_older_version_are_never_clear_until_rescored(
    session: Session, threshold: None
) -> None:
    centre, actor = _world(session)
    sevadar = _sevadar(session, centre.id)
    _upload(session, centre.id, actor, [_row(str(n), at=_day(n)) for n in range(3)])
    assert [g.bulk_acceptable for g in _people(session, centre.id)] == [True]
    _make_stale(session)

    [group] = _people(session, centre.id)

    assert [c.target_id for c in group.candidates] == [sevadar.id]
    assert (group.clear, group.bulk_acceptable) == (False, False)
    assert preview_accept_clear(session, centre_id=centre.id) == []
    matcher.run_matching(session, centre_id=centre.id, record_ids=None, actor_id=actor)
    session.commit()
    [group] = _people(session, centre.id)
    assert (group.clear, group.bulk_acceptable) == (True, True)
    versions = {c.algorithm_version for c in session.exec(select(AttendanceMatchCandidate))}
    assert versions == {"import-match-v4"}


def _assert_nothing_accepted(
    session: Session, sevadar: Sevadar, records: list, skipped: list, count: int
) -> None:
    assert sorted(s.reason for s in skipped) == ["not_clear"] * count
    assert all(_fresh(session, r).state in matcher.QUEUE_STATES for r in records)
    rows = session.exec(select(SevadarAttendance).where(SevadarAttendance.sevadar_id == sevadar.id))
    assert rows.all() == []


def test_accept_clear_apply_refuses_a_person_whose_scores_went_stale(
    session: Session, threshold: None
) -> None:
    centre, actor = _world(session)
    sevadar = _sevadar(session, centre.id)
    records = _upload(session, centre.id, actor, [_row(str(n), at=_day(n)) for n in range(3)])
    [item] = preview_accept_clear(session, centre_id=centre.id)
    _make_stale(session)

    result = apply_accept_clear(session, centre_id=centre.id, items=[item], actor_id=actor)
    session.commit()

    assert (result.matched, result.action_id) == (0, None)
    _assert_nothing_accepted(session, sevadar, records, result.skipped, 3)


@pytest.mark.authorisation_unit
def test_accept_clear_route_refuses_a_person_whose_scores_went_stale(
    authz_client, session: Session, threshold: None
) -> None:
    centre, actor = _world(session)
    sevadar = _sevadar(session, centre.id)
    records = _upload(session, centre.id, actor, [_row(str(n), at=_day(n)) for n in range(3)])
    authz_client.set_user(session.get(User, actor))
    url = f"{API}/attendance-intake/bulk/accept-clear"
    items = authz_client.post(f"{url}/preview").json()
    assert len(items) == 1
    _make_stale(session)

    response = authz_client.post(f"{url}/apply", json={"items": items})

    assert response.status_code == 200, response.text
    result = ActionResult(**response.json())
    assert (result.matched, result.action_id) == (0, None)
    _assert_nothing_accepted(session, sevadar, records, result.skipped, 3)
