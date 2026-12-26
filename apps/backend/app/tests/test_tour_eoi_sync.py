"""Tour EOI sync: upsert/mirror semantics, matching, answers/questions mirror,
failure isolation, removal guard, idempotency, locking, audit and key hygiene."""

from __future__ import annotations

import logging
import tempfile
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlmodel import Session, select

from app.core import file_lock
from app.core.config import settings
from app.models.audit_log import AuditLog
from app.models.role_enum import Role
from app.models.sevadar import SevadarStatus
from app.models.tour_allocation import TourAllocationContact
from app.models.tour_eoi import TourEoiQuestion, TourEoiSubmission, TourEoiSyncRun
from app.services import tour_eoi_sync
from app.services.tour_allocation_candidates import candidates
from app.services.tour_allocation_identity import effective_person, identity_signature
from app.services.tour_eoi_client import FORMAT_ERROR
from app.tests.tour_eoi_support import (
    API,
    KEY,
    answers_fixture_payload,
    configure,
    fixture_payload,
    item,
    make_centre,
    make_sevadar,
    payload,
    raising,
    run_lock_held_by_another_process,
    run_lock_held_elsewhere,
    run_lock_is_free,
    transport_for,
    user_with,
)

pytestmark = pytest.mark.unit

# Captured at import, before conftest's autouse fixture points it at a temp dir.
_CONFIGURED_LOCK_PATH = tour_eoi_sync.lock_path

FORM = "10000000-0000-0000-0000-000000000003"
Q_OVERALL = "q-overall"
Q_SAT = "q-sat"
Q_QA = "q-qa-listen"
Q_COMMENT = "q-comment"
Q_SEVA = "q-seva"
Q_RETIRED = "q-retired"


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


@pytest.fixture(autouse=True)
def _configured(monkeypatch):
    configure(monkeypatch)


@pytest.fixture
def mel(session):
    return make_centre(session, "MEL", "Melbourne")


def _sync(session: Session, body=None, *, trigger: str = "SCHEDULED", fetch=None, **kw):
    fetch = fetch or transport_for(body)
    run = tour_eoi_sync.run_sync(session, trigger=trigger, fetch=fetch, **kw)
    assert run is not None
    return run


def _rows(session: Session) -> dict[str, TourEoiSubmission]:
    session.expire_all()
    return {r.remote_id: r for r in session.exec(select(TourEoiSubmission)).all()}


def _snapshot(session: Session) -> list[tuple]:
    return sorted(
        (
            r.remote_id,
            r.external_reference_id,
            r.initials,
            r.availability,
            tuple(r.unavailable_dates or ()),
            r.match_status,
            r.updated_at,
        )
        for r in _rows(session).values()
    )


# ---------------------------------------------------------------------------
# Happy path + idempotency
# ---------------------------------------------------------------------------


def test_golden_fixture_sync_creates_and_matches(session, mel):
    raj = make_sevadar(session, mel, 4521, "Raj", "Kumar")
    sunita = make_sevadar(session, mel, 1188, "Sunita", "Sharma")  # initials "SS" != "S.K."

    run = _sync(session, fixture_payload())

    assert (run.status, run.trigger, run.error) == ("SUCCEEDED", "SCHEDULED", None)
    assert (run.fetched, run.created, run.updated, run.removed) == (5, 5, 0, 0)
    assert run.finished_at >= run.started_at
    rows = _rows(session)
    first = rows["6f1c2a9e-1111-4b7e-9c55-6a0f3c1d2e01"]
    assert first.centre_id == mel.id
    assert first.legacy_sevadar_id == 4521
    # tour-eoi sends dotted initials ("R.K."); punctuation is ignored when matching.
    assert (first.initials, first.match_status, first.sevadar_id) == ("R.K.", "MATCHED", raj.id)
    assert first.availability == "partial"
    assert first.unavailable_dates == ["Saturday, 27 March 2027", "Tour Week — 21–25 April 2027"]
    assert first.remote_submitted_at == datetime(2026, 9, 14, 3, 12, 45, 123456, tzinfo=UTC)
    assert first.remote_updated_at == datetime(2026, 9, 20, 9, 30, 0, tzinfo=UTC)
    assert first.access_active is True
    assert first.answers is None  # the old feed carries no answers
    second = rows["6f1c2a9e-2222-4b7e-9c55-6a0f3c1d2e02"]
    assert (second.match_status, second.sevadar_id) == ("CHECK_INITIALS", sunita.id)
    assert second.unavailable_dates == []
    assert rows["6f1c2a9e-5555-4b7e-9c55-6a0f3c1d2e05"].access_active is False
    not_recorded = rows["6f1c2a9e-4444-4b7e-9c55-6a0f3c1d2e04"]
    assert (not_recorded.availability, not_recorded.unavailable_dates) == (None, None)
    assert not_recorded.match_status == "NOT_FOUND"
    assert session.exec(select(TourEoiQuestion)).all() == []


def test_golden_answers_fixture_mirrors_answers_and_questions(session, mel):
    raj = make_sevadar(session, mel, 4521, "Raj", "Kumar")

    run = _sync(session, answers_fixture_payload())

    assert (run.status, run.fetched, run.created) == ("SUCCEEDED", 5, 5), run.error
    rows = _rows(session)
    first = rows["6f1c2a9e-1111-4b7e-9c55-6a0f3c1d2e01"]
    assert (first.match_status, first.sevadar_id) == ("MATCHED", raj.id)
    assert first.answers == {
        "20000000-0000-0000-0000-000000000001": False,
        "20000000-0000-0000-0000-000000000002": True,
        "20000000-0000-0000-0000-000000000003": False,
        "20000000-0000-0000-0000-000000000004": False,
        "20000000-0000-0000-0000-000000000005": "Can only help on the Friday evening.",
        "20000000-0000-0000-0000-000000000006": True,
        "20000000-0000-0000-0000-000000000008": "0491 570 156",
    }
    # An answer to the retired question is kept.
    retired = rows["6f1c2a9e-3333-4b7e-9c55-6a0f3c1d2e03"].answers
    assert retired is not None and retired["20000000-0000-0000-0000-000000000007"] is False
    questions = {q.remote_id: q for q in session.exec(select(TourEoiQuestion)).all()}
    assert len(questions) == 8
    assert questions["20000000-0000-0000-0000-000000000007"].active is False
    assert questions["20000000-0000-0000-0000-000000000007"].position == -1
    assert questions["20000000-0000-0000-0000-000000000008"].question_type == "short_text"
    assert {q.centre_id for q in questions.values()} == {mel.id}

    again = _sync(session, answers_fixture_payload())
    assert (again.created, again.updated, again.removed) == (0, 0, 0)


def test_same_snapshot_twice_is_a_no_op(session, mel):
    make_sevadar(session, mel, 4521, "Raj", "Kumar")
    _sync(session, fixture_payload())
    before = _snapshot(session)

    again = _sync(session, fixture_payload())

    assert (again.created, again.updated, again.removed) == (0, 0, 0)
    assert again.status == "SUCCEEDED"
    assert _snapshot(session) == before


def test_one_run_fetches_and_mirrors_every_configured_location(session, mel, monkeypatch):
    syd = make_centre(session, "SYD", "Sydney")
    mel_person = make_sevadar(session, mel, 101, "Asha", "Rao")
    # SIMS v1 identifiers are NOT unique across centre databases.
    syd_person = make_sevadar(session, syd, 101, "Sam", "Young")
    monkeypatch.setattr(
        settings,
        "TOUR_EOI_LOCATION_CENTRES",
        "melbourne:MEL,sydney:SYD",
    )

    mel_item = item(1, "101", "A.R.")
    syd_item = item(2, "101", "S.Y.")
    bodies = {
        "melbourne": payload([mel_item]),
        "sydney": {**payload([syd_item]), "location": "sydney"},
    }

    def fetch(url, headers, timeout):
        location = url.rsplit("=", 1)[-1]
        return transport_for(bodies[location])(url, headers, timeout)

    run = _sync(session, fetch=fetch)

    assert (run.fetched, run.created, run.updated, run.removed) == (2, 2, 0, 0)
    rows = _rows(session)
    assert rows[mel_item["id"]].centre_id == mel.id
    assert rows[mel_item["id"]].sevadar_id == mel_person.id
    assert rows[syd_item["id"]].centre_id == syd.id
    assert rows[syd_item["id"]].sevadar_id == syd_person.id


def test_sydney_verified_visitors_become_sydney_candidates_by_exact_id(session, mel, monkeypatch):
    syd = make_centre(session, "SYD", "Sydney")
    monkeypatch.setattr(settings, "TOUR_EOI_LOCATION_CENTRES", "sydney:SYD")
    legacy = make_sevadar(session, mel, 842, "Test", "Legacy", status=SevadarStatus.ACTIVE)
    card = make_sevadar(session, mel, None, "Test", "Card", status=SevadarStatus.ACTIVE)
    card.card_id = "00315"
    session.add(card)
    session.commit()
    items = [item(1, "842", "T.L."), item(2, "00315", "TC", availability="partial")]
    feed = {**payload(items), "location": "sydney"}

    assert _sync(session, feed).status == "SUCCEEDED"
    rows = _rows(session)
    for entry, person in zip(items, (legacy, card), strict=True):
        row = rows[entry["id"]]
        assert (row.match_status, row.sevadar_id, row.centre_id) == ("MATCHED", person.id, syd.id)
    assert {
        (p.sevadar_id, p.source_location_slug, p.source_centre_id, p.source_centre_name)
        for p in candidates(session, "sydney")
    } == {(p.id, "sydney", syd.id, "Sydney") for p in (legacy, card)}
    assert candidates(session, "melbourne") == []

    # An unchanged remote response must be re-evaluated if its ID later has two owners.
    perth = make_centre(session, "PER", "Perth")
    make_sevadar(session, perth, 842, "Other", "Person", status=SevadarStatus.CLOSED)
    assert _sync(session, feed).status == "SUCCEEDED"
    ambiguous = _rows(session)[items[0]["id"]]
    assert (ambiguous.match_status, ambiguous.sevadar_id) == ("AMBIGUOUS", None)
    assert [p.sevadar_id for p in candidates(session, "sydney")] == [card.id]


@pytest.mark.parametrize(
    "change", [{"access_active": False}, {"availability": "no"}, {"initials": "ZZ"}]
)
def test_sydney_visitor_cannot_allocate_using_a_superseded_yes(session, mel, monkeypatch, change):
    make_centre(session, "SYD", "Sydney")
    make_sevadar(session, mel, 842, "Test", "Visitor", status=SevadarStatus.ACTIVE)
    monkeypatch.setattr(settings, "TOUR_EOI_LOCATION_CENTRES", "sydney:SYD")
    first = item(1, "842", "TV")
    later = item(2, "0842", "TV", submitted_at="2026-09-15T00:00:00Z") | change
    assert _sync(session, {**payload([first, later]), "location": "sydney"}).status == "SUCCEEDED"
    assert _rows(session)[first["id"]].match_status == "MATCHED"
    assert candidates(session, "sydney") == []


def test_newer_local_match_does_not_hide_sydney_visitor_with_same_legacy_id(
    session, mel, monkeypatch
):
    syd = make_centre(session, "SYD", "Sydney")
    monkeypatch.setattr(settings, "TOUR_EOI_LOCATION_CENTRES", "sydney:SYD")
    visitor = make_sevadar(session, mel, 842, "Test", "Visitor", status=SevadarStatus.ACTIVE)
    local = make_sevadar(session, syd, 842, "Test", "Local", status=SevadarStatus.ACTIVE)
    visitor.card_id = "4000999"
    session.add(visitor)
    session.commit()
    first = item(1, "4000999", "TV")
    later = item(2, "842", "TL", submitted_at="2026-09-15T00:00:00Z")
    assert _sync(session, {**payload([first, later]), "location": "sydney"}).status == "SUCCEEDED"
    assert {p.sevadar_id for p in candidates(session, "sydney")} == {visitor.id, local.id}


def test_sydney_verified_visitors_do_not_bypass_conflicting_or_missing_evidence(
    session, mel, monkeypatch
):
    syd = make_centre(session, "SYD", "Sydney")
    monkeypatch.setattr(settings, "TOUR_EOI_LOCATION_CENTRES", "sydney:SYD")
    # Never fall back across centres to bypass a Sydney record's initials check.
    local = make_sevadar(session, syd, 851, "Local", "Person", status=SevadarStatus.ACTIVE)
    make_sevadar(session, mel, 851, "Test", "Person", status=SevadarStatus.ACTIVE)
    make_sevadar(session, mel, 852, "Wrong", "Initials", status=SevadarStatus.ACTIVE)
    closed = make_sevadar(session, mel, 853, "Test", "Person", status=SevadarStatus.CLOSED)
    card = make_sevadar(session, mel, None, "Test", "Person", status=SevadarStatus.ACTIVE)
    card.card_id = "3000854"
    colliding_card = make_sevadar(session, mel, None, "Test", "Person", status=SevadarStatus.ACTIVE)
    make_sevadar(session, mel, 855, "Wrong", "Initials", status=SevadarStatus.ACTIVE)
    colliding_card.card_id = "855"
    session.add_all([card, colliding_card])
    session.commit()
    items = [
        item(1, "851", "TP"),  # local mismatch takes precedence
        item(2, "852", "TP"),  # exact foreign ID but wrong initials
        item(3, "853", "TP"),  # valid exact ID and initials, regardless of profile status
        item(4, "854", "TP"),  # derived sequence is not an exact foreign card
        item(5, "3000854", "TP", access_active=False),
        item(6, "855", "TP"),  # exact card and legacy ID owned by different visitors
    ]
    assert _sync(session, {**payload(items), "location": "sydney"}).status == "SUCCEEDED"
    mirrored = _rows(session)
    rows = [mirrored[entry["id"]] for entry in items]
    assert (rows[0].match_status, rows[0].sevadar_id) == ("CHECK_INITIALS", local.id)
    assert rows[1].match_status != "MATCHED"
    assert (rows[2].match_status, rows[2].sevadar_id) == ("MATCHED", closed.id)
    assert (rows[3].match_status, rows[3].sevadar_id) == ("NOT_FOUND", None)
    assert (rows[5].match_status, rows[5].sevadar_id) == ("AMBIGUOUS", None)
    assert [(c.submission_id, c.sevadar_id) for c in candidates(session, "sydney")] == [
        (rows[2].id, closed.id)
    ]


@pytest.mark.parametrize(
    "source,code", [("melbourne", "MEL"), ("perth", "PER"), ("sydney-regional", "SYD")]
)
def test_other_verified_forms_do_not_use_sydney_visitor_id_matching(
    session, source, code, monkeypatch
):
    make_centre(session, code, source.title())
    other = make_centre(session, "ADL", "Adelaide")
    person = make_sevadar(session, other, 801, "Test", "Person", status=SevadarStatus.ACTIVE)
    monkeypatch.setattr(settings, "TOUR_EOI_LOCATION_CENTRES", f"{source}:{code}")
    entry = item(1, "801", "TP")
    assert _sync(session, {**payload([entry]), "location": source}).status == "SUCCEEDED"
    row = _rows(session)[entry["id"]]
    assert (row.match_status, row.sevadar_id) == ("NOT_FOUND", None)
    destination = "sydney" if source == "sydney-regional" else source
    assert candidates(session, destination, sevadar_id=person.id) == []


def test_regional_guest_review_survives_resync_not_changed_evidence(session, mel, monkeypatch):
    syd = make_centre(session, "SYD", "Sydney")
    person = make_sevadar(session, syd, 102, "Sample", "Person")
    monkeypatch.setattr(settings, "TOUR_EOI_LOCATION_CENTRES", "sydney:SYD,sydney-regional:SYD")
    monkeypatch.setattr(settings, "TOUR_EOI_INCLUDE_GUESTS", True)
    # Deliberately reuse remote ids between two feeds mapped to the same local DB.
    verified = item(1, "102", "SP")
    guest = {**item(1, "", ""), "identity_mode": "guest", "guest_name": "Sample Person"}
    sources = {"sydney": [verified], "sydney-regional": [guest]}

    def fetch(url, headers, timeout):
        assert "/allocation/submissions?" in url
        slug = url.rsplit("=", 1)[-1]
        return transport_for({**payload(sources[slug]), "location": slug})(url, headers, timeout)

    def sync():
        result = _sync(session, fetch=fetch)
        assert result.status == "SUCCEEDED", result.error
        return {r.location_slug: r for r in session.exec(select(TourEoiSubmission))}

    rows = sync()
    reviewed = rows["sydney-regional"]
    assert reviewed.sevadar_id is None and rows["sydney"].sevadar_id == person.id
    reviewed.sevadar_id, reviewed.match_status, reviewed.guest_match_version = (
        person.id,
        "MATCHED",
        1,
    )
    session.commit()
    assert sync()["sydney-regional"].sevadar_id == person.id
    guest["guest_name"] = "Corrected Name"
    assert sync()["sydney-regional"].sevadar_id is None
    assert reviewed.guest_match_version == 2
    sources["sydney-regional"] = []
    rows = sync()
    assert rows["sydney"].snapshot_present and not rows["sydney-regional"].snapshot_present


@pytest.mark.parametrize("mapped_code", ["MEL", "DRW"])
def test_darwin_guest_manual_host_match_survives_refresh_without_automatic_host_matching(
    session, mel, authz_client, monkeypatch, mapped_code
):
    drw = make_centre(session, "DRW", "Darwin")
    syd = make_centre(session, "SYD", "Sydney")
    host = make_sevadar(session, mel, 1234, "Sample", "Host", status=SevadarStatus.ACTIVE)
    source = make_sevadar(session, drw, 2345, "Sample", "Source", status=SevadarStatus.ACTIVE)
    outsider = make_sevadar(session, syd, 3456, "Sample", "Other", status=SevadarStatus.ACTIVE)
    make_sevadar(session, mel, 4567, "Sample", "Blocked", status=SevadarStatus.BLOCKED)
    monkeypatch.setattr(
        settings, "TOUR_EOI_LOCATION_CENTRES", f"melbourne:MEL,darwin:{mapped_code}"
    )
    monkeypatch.setattr(settings, "TOUR_EOI_INCLUDE_GUESTS", True)
    authz_client.set_user(user_with(session, "planner@example.test", (Role.NATIONAL_ADMIN, None)))
    guest = {**item(1, "", ""), "identity_mode": "guest", "guest_name": "Sample Host"}
    duplicate = {**item(2, "", ""), "identity_mode": "guest", "guest_name": "Another Guest"}
    verified = item(3, "1234", "S.H.")

    def fetch(url, headers, timeout):
        slug = url.rsplit("=", 1)[-1]
        items = [guest, duplicate, verified] if slug == "darwin" else []
        return transport_for({**payload(items), "location": slug})(url, headers, timeout)

    assert _sync(session, fetch=fetch).status == "SUCCEEDED"
    rows = _rows(session)
    row, other = rows[guest["id"]], rows[duplicate["id"]]
    assert row.sevadar_id is None
    base = f"{API}/tour-eoi/allocation/melbourne/guests"
    url = f"{base}/{row.id}"
    other_url = f"{base}/{other.id}"
    revision = authz_client.get(url).json()["revision"]
    found = authz_client.get(url + "/people?search=samp")
    assert found.status_code == 200, found.text
    assert {(p["sevadar_id"], p["source_centre_name"]) for p in found.json()} == {
        (source.id, "Darwin"),
        (host.id, "Melbourne"),
    }
    assert (
        authz_client.put(
            url + "/match", json={"revision": revision, "sevadar_id": outsider.id}
        ).status_code
        == 422
    )
    linked = authz_client.put(url + "/match", json={"revision": revision, "sevadar_id": host.id})
    assert linked.status_code == 200, linked.text
    assert (
        authz_client.put(
            other_url + "/match",
            json={
                "revision": authz_client.get(other_url).json()["revision"],
                "sevadar_id": host.id,
            },
        ).status_code
        == 409
    )

    assert _sync(session, fetch=fetch).status == "SUCCEEDED"
    detail = authz_client.get(url).json()
    assert (detail["sevadar_id"], detail["display_name"], detail["source_centre_name"]) == (
        host.id,
        "Sample Host",
        "Darwin",
    )
    (candidate,) = candidates(session, "melbourne", submission_id=row.id)
    assert (candidate.sevadar_id, candidate.source_location_slug, candidate.source_centre_name) == (
        host.id,
        "darwin",
        "Darwin",
    )
    assert _rows(session)[verified["id"]].sevadar_id is None
    # A withdrawal and later regrant must not resurrect identity, even if
    # upstream keeps the guest name and remote revision exactly the same.
    guest["access_active"] = False
    assert _sync(session, fetch=fetch).status == "SUCCEEDED"
    assert authz_client.get(url).status_code == 404
    assert not candidates(session, "melbourne", submission_id=row.id)
    guest["access_active"] = True
    assert _sync(session, fetch=fetch).status == "SUCCEEDED"
    assert authz_client.get(url).json()["sevadar_id"] is None


def test_legacy_mirror_adopted_only_by_original_source_even_when_synced_last(
    session, mel, monkeypatch
):
    original = item(1, "101", "AR")
    q = _question("shared", "Original question", "yes_no", 1)
    assert _sync(session, feed([original], [q])).status == "SUCCEEDED"
    old_sub = session.exec(select(TourEoiSubmission)).one()
    old_question = session.exec(select(TourEoiQuestion)).one()
    old_sub.location_slug = old_question.location_slug = None  # pre-0151 data
    session.commit()
    monkeypatch.setattr(settings, "TOUR_EOI_LOCATION_CENTRES", "another:MEL,melbourne:MEL")

    def fetch(url, headers, timeout):
        slug = url.rsplit("=", 1)[-1]
        source = (
            feed([original], [q])
            if slug == "melbourne"
            else feed([item(1, "202", "JB")], [{**q, "prompt": "Other question"}])
        )
        return transport_for({**source, "location": slug})(url, headers, timeout)

    assert _sync(session, fetch=fetch).status == "SUCCEEDED"
    assert old_sub.location_slug == old_question.location_slug == "melbourne"
    assert old_sub.external_reference_id == "101" and old_question.prompt == "Original question"
    assert len(session.exec(select(TourEoiSubmission)).all()) == 2
    assert len(session.exec(select(TourEoiQuestion)).all()) == 2


def test_changed_field_counts_as_update(session, mel):
    _sync(session, fixture_payload())
    changed = fixture_payload()
    target = next(i for i in changed["items"] if i["id"] == "6f1c2a9e-2222-4b7e-9c55-6a0f3c1d2e02")
    target["availability"] = "no"
    target["access_active"] = False
    target["updated_at"] = "2026-09-20T00:00:00.000001Z"

    run = _sync(session, changed)

    assert (run.created, run.updated, run.removed) == (0, 1, 0)
    row = _rows(session)["6f1c2a9e-2222-4b7e-9c55-6a0f3c1d2e02"]
    assert (row.availability, row.access_active) == ("no", False)
    assert row.remote_updated_at == datetime(2026, 9, 20, 0, 0, 0, 1, tzinfo=UTC)


def test_new_sevadar_rematches_existing_row(session, mel):
    _sync(session, fixture_payload())
    assert _rows(session)["6f1c2a9e-1111-4b7e-9c55-6a0f3c1d2e01"].match_status == "NOT_FOUND"
    raj = make_sevadar(session, mel, 4521, "Raj", "Kumar")

    run = _sync(session, fixture_payload())

    assert run.updated == 1
    row = _rows(session)["6f1c2a9e-1111-4b7e-9c55-6a0f3c1d2e01"]
    assert (row.match_status, row.sevadar_id) == ("MATCHED", raj.id)


def test_duplicate_remote_ids_are_deduped(session, mel):
    older = item(1, "12", "AB", availability="no", updated_at="2026-09-14T00:00:00Z")
    newer = item(1, "12", "AB", availability="yes", updated_at="2026-09-15T00:00:00Z")
    run = _sync(session, payload([older, newer]))
    assert (run.fetched, run.created) == (1, 1)
    assert _rows(session)[older["id"]].availability == "yes"


def test_not_recorded_dates_are_sql_null(session, mel):
    unrecorded = item(1, "12", "AB", availability=None)
    unrecorded["unavailable_dates"] = None
    rows = [unrecorded, item(2, "13", "CD")]
    _sync(session, payload(rows))

    stored = dict(
        session.execute(
            text("SELECT remote_id, unavailable_dates IS NULL FROM tour_eoi_submission")
        ).all()
    )

    assert stored == {rows[0]["id"]: 1, rows[1]["id"]: 0}  # [] stays an empty list
    assert _rows(session)[rows[0]["id"]].unavailable_dates is None
    assert _sync(session, payload(rows)).updated == 0


# ---------------------------------------------------------------------------
# Answers + questions
# ---------------------------------------------------------------------------


def test_sync_mirrors_answers_and_questions(session, mel):
    make_sevadar(session, mel, 101, "Asha", "Rao", status=SevadarStatus.ACTIVE)
    answers = {
        Q_OVERALL: True,
        Q_QA: False,
        Q_COMMENT: "  Friday only  ",
        Q_SEVA: ["Parking", " ", 7],
        Q_SAT: "",
        "q-bad": {"nested": 1},
        "q-number": 3,
    }
    _sync(session, feed([answered(1, "101", "A.R.", answers)]))

    sub = session.exec(select(TourEoiSubmission)).one()
    assert sub.answers == {
        Q_OVERALL: True,
        Q_QA: False,
        Q_COMMENT: "Friday only",
        Q_SEVA: ["Parking"],
    }
    questions = {q.remote_id: q for q in session.exec(select(TourEoiQuestion)).all()}
    assert set(questions) == {q["id"] for q in QUESTIONS}
    assert questions[Q_RETIRED].active is False
    assert questions[Q_SEVA].options == ["Parking", "Kitchen"]
    assert {q.centre_id for q in questions.values()} == {mel.id}

    # An older feed (no questions, no answers): answers become unknown, the
    # mirrored questions are left alone.
    run = _sync(session, payload([item(1, "101", "A.R.")]))
    assert run.updated == 1
    session.expire_all()
    assert session.exec(select(TourEoiSubmission)).one().answers is None
    assert len(session.exec(select(TourEoiQuestion)).all()) == len(QUESTIONS)

    # Questions dropped upstream are removed; edits are applied.
    edited = [dict(q, prompt="Renamed") if q["id"] == Q_SAT else q for q in QUESTIONS[:-1]]
    _sync(session, feed([answered(1, "101", "A.R.", {Q_OVERALL: True})], edited))
    session.expire_all()
    questions = {q.remote_id: q for q in session.exec(select(TourEoiQuestion)).all()}
    assert Q_RETIRED not in questions
    assert questions[Q_SAT].prompt == "Renamed"

    # Re-syncing the same snapshot is a no-op.
    again = _sync(session, feed([answered(1, "101", "A.R.", {Q_OVERALL: True})], edited))
    assert (again.created, again.updated, again.removed) == (0, 0, 0)


def test_long_text_answers_round_trip_up_to_tour_eoi_limit(session, mel):
    make_sevadar(session, mel, 101, "Asha", "Rao", status=SevadarStatus.ACTIVE)
    comment = "x" * 5000
    _sync(session, feed([answered(1, "101", "A.R.", {Q_COMMENT: comment + "y"})]))
    assert session.exec(select(TourEoiSubmission)).one().answers == {Q_COMMENT: comment}


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------


def test_match_statuses(session, mel):
    other = make_centre(session, "SYD", "Sydney")
    matched = make_sevadar(session, mel, 101, "Raj", "Kumar")
    mismatch = make_sevadar(session, mel, 102, "Raj", "Kumar")
    make_sevadar(session, mel, 104, "Amar", "Singh")
    make_sevadar(session, other, 104, "Amar", "Sandhu")  # same SIMS v1 id twice
    closed = make_sevadar(session, mel, 105, "Gurpreet", "Kaur", status=SevadarStatus.CLOSED)
    middle = make_sevadar(session, mel, 106, "Raj", "Singh", middle="Kumar")
    cased = make_sevadar(session, other, 107, "harpreet", "gill")
    surname = make_sevadar(session, mel, 108, "Anna", "van der Berg")
    multi_first = make_sevadar(session, mel, 109, "Raj Kumar", "Singh", middle="Pal")
    multi_last = make_sevadar(session, mel, 110, "Raj", "Kumar Singh", middle="Pal")

    items = [
        item(1, "101", "RK"),
        item(2, "102", "KR"),
        item(4, "104", "AS"),
        item(5, "105", "GK"),
        item(6, "106", "RS"),
        item(7, "106", "RKS"),
        item(8, "107", "h.g."),
        item(9, "999999", "ZZ"),
        item(10, "AB12", "RK"),
        item(11, "", "RK"),
        item(12, "1234567890", "RK"),  # 10 digits
        item(13, " 101", "RK"),
        item(14, "108", "AB"),
        item(15, "108", "AV"),
        item(16, "101", ""),
        item(17, "109", "RKS"),
        item(18, "109", "RKPS"),
        item(19, "110", "RKS"),
        item(20, "109", "RPS"),
    ]
    run = _sync(session, payload(items))
    assert run.status == "SUCCEEDED", run.error

    got = {int(r.remote_id[-2:]): (r.match_status, r.sevadar_id) for r in _rows(session).values()}
    assert got == {
        1: ("MATCHED", matched.id),
        2: ("CHECK_INITIALS", mismatch.id),
        4: ("AMBIGUOUS", None),
        5: ("MATCHED", closed.id),  # any centre / status is a candidate
        6: ("MATCHED", middle.id),  # first + last
        7: ("MATCHED", middle.id),  # full sequence incl. middle name
        8: ("MATCHED", cased.id),  # case and punctuation insensitive
        9: ("NOT_FOUND", None),
        10: ("INVALID_REFERENCE", None),
        11: ("INVALID_REFERENCE", None),
        12: ("NOT_FOUND", None),  # too long for a v1 ID but a valid card format
        13: ("INVALID_REFERENCE", None),
        14: ("MATCHED", surname.id),  # last word of a multi-word surname
        15: ("MATCHED", surname.id),  # first word of a multi-word surname
        16: ("CHECK_INITIALS", matched.id),  # no initials to compare
        17: ("MATCHED", multi_first.id),  # full first + last sequence, middle left out
        18: ("MATCHED", multi_first.id),  # full sequence incl. middle name
        19: ("MATCHED", multi_last.id),  # full first + last sequence, middle left out
        20: ("CHECK_INITIALS", multi_first.id),  # drops a first-name word
    }
    legacy = {int(r.remote_id[-2:]): r.legacy_sevadar_id for r in _rows(session).values()}
    assert legacy[1] == 101 and legacy[10] is None and legacy[12] is None


def test_verified_canonical_card_sequence_matches_only_a_unique_native_v2_person(session, mel):
    other = make_centre(session, "SYD", "Sydney")
    local = make_sevadar(session, mel, None, "Ada", "Roy")
    foreign = make_sevadar(session, other, None, "Ada", "Roy")
    collision = make_sevadar(session, mel, None, "Bea", "Roy")
    make_sevadar(session, mel, 781, "Another", "Person")
    local.card_id, foreign.card_id, collision.card_id = "3000780", "2000780", "3000781"
    session.add_all([local, foreign, collision])
    session.commit()
    items = [
        item(1, "780", "AR"),
        item(2, "780", "WR"),
        item(3, "780", "AR", access_active=False),
        item(4, "781", "BR"),
        item(5, "3000780", "AR"),
    ]
    run = _sync(session, payload(items))
    assert run.status == "SUCCEEDED", run.error
    found = _rows(session)
    assert [(found[i["id"]].match_status, found[i["id"]].sevadar_id) for i in items] == [
        ("MATCHED", local.id),
        ("CHECK_INITIALS", None),
        ("NOT_FOUND", None),
        ("AMBIGUOUS", None),
        ("MATCHED", local.id),
    ]


def test_overlong_reference_is_truncated_and_invalid(session, mel):
    """tour-eoi allows 100-char references; one must not fail the whole sync."""
    ref = "4" * 100
    rows = [item(1, ref, "RK"), item(2, "4521", "RK")]

    run = _sync(session, payload(rows))

    assert (run.status, run.created) == ("SUCCEEDED", 2), run.error
    row = _rows(session)[rows[0]["id"]]
    assert row.external_reference_id == ref[:64]
    assert (row.match_status, row.legacy_sevadar_id) == ("INVALID_REFERENCE", None)
    assert _sync(session, payload(rows)).updated == 0  # truncation is stable


def test_verified_feed_reference_matches_exact_local_card_or_legacy_id(session, mel):
    other = make_centre(session, "SYD", "Sydney")
    both = make_sevadar(session, mel, 101, "Ada", "Roy")
    card_only = make_sevadar(session, mel, None, "Ada", "Roy")
    long_card = make_sevadar(session, mel, None, "Ada", "Roy")
    foreign = make_sevadar(session, other, None, "Ada", "Roy")
    legacy_only = make_sevadar(session, mel, 404, "Ada", "Roy")
    both.card_id, card_only.card_id = "101", "00302"
    long_card.card_id, foreign.card_id, legacy_only.card_id = "7" * 32, "00203", "00404"
    session.add_all([both, card_only, long_card, foreign, legacy_only])
    session.commit()

    items = [
        item(1, "101", "AR"),  # two lookup paths, one person
        item(2, "00302", "AR"),
        item(3, "302", "AR"),  # do not strip leading zeros from cards
        item(4, "00302", "JR"),  # a card does not bypass initials
        item(5, "7" * 32, "AR"),
        item(6, "00203", "AR"),  # foreign card alone cannot identify a local applicant
        item(7, "404", "AR"),  # canonical v1 reference; a different local card is fine
        item(8, "3302", "AR"),  # do not remove a guessed centre prefix
        item(9, "7" * 33, "AR"),
        item(10, "００３０２", "AR"),
        item(11, "00404", "AR"),  # historical zero-padded v1 reference and exact card
        item(12, "00302", "AR", access_active=False),
    ]
    run = _sync(session, payload(items))
    assert run.status == "SUCCEEDED", run.error
    assert {
        int(r.remote_id[-2:]): (r.match_status, r.sevadar_id) for r in _rows(session).values()
    } == {
        1: ("MATCHED", both.id),
        2: ("MATCHED", card_only.id),
        3: ("NOT_FOUND", None),
        4: ("CHECK_INITIALS", card_only.id),
        5: ("MATCHED", long_card.id),
        6: ("NOT_FOUND", None),
        7: ("MATCHED", legacy_only.id),
        8: ("NOT_FOUND", None),
        9: ("INVALID_REFERENCE", None),
        10: ("INVALID_REFERENCE", None),
        11: ("MATCHED", legacy_only.id),
        12: ("NOT_FOUND", None),
    }
    assert _sync(session, payload(items)).updated == 0


def test_hosted_interstate_feed_uses_source_home_for_both_identifier_types(
    session, mel, monkeypatch
):
    monkeypatch.setattr(settings, "TOUR_EOI_LOCATION_CENTRES", "adelaide:MEL")
    adl = make_centre(session, "ADL", "Adelaide")
    home = make_sevadar(session, adl, None, "Test", "Person")
    host = make_sevadar(session, mel, 30123, "Test", "Person")
    home.card_id, host.card_id = "30123", "30456"
    session.add_all([home, host])
    session.commit()
    items = [item(1, "30123", "TP"), item(2, "30456", "TP")]
    run = _sync(session, {**payload(items), "location": "adelaide"})
    assert run.status == "SUCCEEDED", run.error
    rows = _rows(session)
    assert rows[items[0]["id"]].centre_id == mel.id  # stored at the host
    assert rows[items[0]["id"]].sevadar_id == home.id  # but matched to the source home
    assert rows[items[1]["id"]].match_status == "NOT_FOUND"


def test_new_local_card_is_rechecked_on_refresh_and_never_breaks_an_id_tie(session, mel):
    before = item(1, "777", "TO")

    def sync():
        run = _sync(session, payload([before]))
        assert run.status == "SUCCEEDED", run.error
        row = _rows(session)[before["id"]]
        return row.match_status, row.sevadar_id

    assert sync() == ("NOT_FOUND", None)
    card_owner = make_sevadar(session, mel, None, "Test", "One")
    card_owner.card_id = "777"
    session.add(card_owner)
    session.commit()
    assert sync() == ("MATCHED", card_owner.id)
    make_sevadar(session, mel, 777, "Different", "Initials")
    assert sync() == ("AMBIGUOUS", None)
    card_owner.simsv1_sevadar_id = 777
    session.add(card_owner)
    session.commit()
    assert sync() == ("AMBIGUOUS", None)  # two legacy owners; card cannot break the tie


def test_existing_reference_never_overrides_a_reviewed_contact(session, mel):
    first = make_sevadar(session, mel, None, "Test", "Person")
    second = make_sevadar(session, mel, None, "Test", "Person")
    before = item(1, "120", "TP")
    assert _sync(session, payload([before])).status == "SUCCEEDED"
    row = _rows(session)[before["id"]]
    contact = TourAllocationContact(
        submission_id=row.id,
        identity_hash=identity_signature(row),
        confirmed_host="melbourne",
        confirmed_sevadar_id=first.id,
    )
    session.add(contact)
    session.commit()
    for profile, card, status, native, effective in [
        (second, "120", "AMBIGUOUS", None, None),
        (second, None, "NOT_FOUND", None, first.id),
        (first, "120", "MATCHED", first.id, first.id),
    ]:
        profile.card_id = card
        session.add(profile)
        session.commit()
        assert _sync(session, payload([before])).status == "SUCCEEDED"
        updated = _rows(session)[row.remote_id]
        assert (updated.match_status, updated.sevadar_id) == (status, native)
        assert effective_person(updated, contact) == effective
        assert contact.confirmed_sevadar_id == first.id


# ---------------------------------------------------------------------------
# Removal (mirror) + guard
# ---------------------------------------------------------------------------


def test_small_mirror_removes_missing_rows(session, mel):
    rows = [item(n, str(n), "AB") for n in range(1, 4)]
    _sync(session, payload(rows))

    run = _sync(session, payload(rows[:2]))

    assert (run.removed, run.warning) == (1, None)
    assert set(_rows(session)) == {rows[0]["id"], rows[1]["id"]}


def test_empty_snapshot_never_removes(session, mel):
    rows = [item(n, str(n), "AB") for n in range(1, 4)]
    _sync(session, payload(rows))

    run = _sync(session, payload([]))

    assert run.status == "SUCCEEDED"
    assert run.removed == 0
    assert run.warning == "Skipped removing 3 rows: snapshot looked incomplete"
    assert len(_rows(session)) == 3


def test_large_removal_is_skipped_with_warning(session, mel):
    rows = [item(n, str(n), "AB") for n in range(1, 21)]  # 20 existing
    _sync(session, payload(rows))

    run = _sync(session, payload(rows[:15]))  # 5 missing = 25% > 20%
    assert (run.removed, run.warning) == (
        0,
        "Skipped removing 5 rows: snapshot looked incomplete",
    )
    assert len(_rows(session)) == 20

    run = _sync(session, payload(rows[:16]))  # 4 missing = 20% -> allowed
    assert (run.removed, run.warning) == (4, None)
    assert len(_rows(session)) == 16


# ---------------------------------------------------------------------------
# Failures: FAILED run, nothing else changes
# ---------------------------------------------------------------------------


def _missing_field() -> dict:
    body = fixture_payload()
    del body["items"][0]["updated_at"]
    return body


def _total_mismatch() -> dict:
    body = fixture_payload()
    body["total"] = len(body["items"]) + 1
    return body


@pytest.mark.parametrize(
    "fetch, expected",
    [
        (
            transport_for({"detail": "Invalid API key"}, 401),
            "tour-eoi returned HTTP 401: Invalid API key",
        ),
        (
            transport_for({"detail": "Integration access is not configured"}, 503),
            "tour-eoi returned HTTP 503: Integration access is not configured",
        ),
        (raising(TimeoutError("boom")), "tour-eoi unreachable (TimeoutError)"),
        (transport_for(raw=b"not json"), FORMAT_ERROR),
        (transport_for(_missing_field()), FORMAT_ERROR),
        (transport_for(_total_mismatch()), FORMAT_ERROR),
    ],
)
def test_failures_record_failed_run_and_change_nothing(session, mel, fetch, expected):
    make_sevadar(session, mel, 4521, "Raj", "Kumar")
    _sync(session, fixture_payload())
    before = _snapshot(session)

    run = _sync(session, fetch=fetch)

    assert (run.status, run.error) == ("FAILED", expected)
    assert (run.fetched, run.created, run.updated, run.removed) == (0, 0, 0, 0)
    assert run.finished_at is not None
    assert _snapshot(session) == before
    assert len(session.exec(select(TourEoiSyncRun)).all()) == 2


def test_failure_mid_apply_rolls_back(session, mel, monkeypatch):
    _sync(session, fixture_payload())
    before = _snapshot(session)
    changed = fixture_payload()
    changed["items"][0]["availability"] = "no"
    changed["items"].append(item(3, "77", "AB"))
    changed["total"] = len(changed["items"])
    real_apply = tour_eoi_sync._apply_snapshot

    def apply_then_fail(db, *args, **kwargs):
        real_apply(db, *args, **kwargs)
        db.flush()  # the writes reached the DB transaction...
        raise RuntimeError(f"db exploded {KEY}")  # ...and must be rolled back

    monkeypatch.setattr(tour_eoi_sync, "_apply_snapshot", apply_then_fail)
    run = _sync(session, changed)

    assert (run.status, run.error) == ("FAILED", "internal error (RuntimeError)")
    assert _snapshot(session) == before


def test_missing_eoi_centre_fails(session):
    run = _sync(session, fixture_payload())
    assert (run.status, run.error) == ("FAILED", "Tour EOI centre MEL not found")
    assert _rows(session) == {}


def test_run_deadline(session, mel, monkeypatch):
    monkeypatch.setattr(tour_eoi_sync, "RUN_DEADLINE_SECONDS", -1)
    run = _sync(session, fixture_payload())
    assert (run.status, run.error) == ("FAILED", "sync timed out")
    assert _rows(session) == {}


def test_key_never_reaches_run_error_audit_or_logs(session, mel, monkeypatch, caplog):
    configure(monkeypatch, key=KEY + " ")  # trailing space: still used (stripped)
    actor = user_with(session, "admin@sims.org.au", (Role.NATIONAL_ADMIN, None))

    def echo(url, headers, timeout):
        assert headers["Authorization"] == f"Bearer {KEY}"
        return 401, iter([f'{{"detail": "no {KEY}"}}'.encode()])

    # Alembic's fileConfig (run by migration tests earlier in the session)
    # disables loggers that already exist; this test needs the sync's logger.
    monkeypatch.setattr(logging.getLogger(tour_eoi_sync.__name__), "disabled", False)
    caplog.set_level(logging.DEBUG)
    runs = [
        _sync(session, fetch=echo, trigger="MANUAL", actor_id=actor.id),
        _sync(session, fetch=raising(ConnectionError(f"cannot connect with {KEY}"))),
    ]

    assert [r.status for r in runs] == ["FAILED", "FAILED"]
    assert runs[0].error == "tour-eoi returned HTTP 401"
    assert runs[1].error == "tour-eoi unreachable (ConnectionError)"
    for run in session.exec(select(TourEoiSyncRun)).all():
        assert KEY not in (run.error or "")
    audits = session.exec(select(AuditLog)).all()
    assert audits
    for audit in audits:
        assert KEY not in (audit.new_value or "")
    assert caplog.records, "expected the failures to be logged"
    for record in caplog.records:
        assert KEY not in record.getMessage()
        assert KEY not in (record.exc_text or "")
    assert KEY not in caplog.text


# ---------------------------------------------------------------------------
# Audit, lock, history
# ---------------------------------------------------------------------------


def test_only_manual_runs_are_audited(session, mel):
    actor = user_with(session, "manual@sims.org.au", (Role.CENTRE_ADMIN, mel.id))
    scheduled = _sync(session, fixture_payload())
    manual = _sync(session, fixture_payload(), trigger="MANUAL", actor_id=actor.id)
    failed = _sync(session, fetch=raising(TimeoutError()), trigger="MANUAL", actor_id=actor.id)

    audits = session.exec(
        select(AuditLog)
        .where(AuditLog.entity_type == "tour_eoi_sync")
        .order_by(AuditLog.created_at, AuditLog.id)
    ).all()
    assert [(a.entity_id, a.action, a.created_by, a.centre_id) for a in audits] == [
        (manual.id, "tour_eoi.sync_manual", actor.id, mel.id),
        (failed.id, "tour_eoi.sync_manual", actor.id, mel.id),
    ]
    assert [(a.field, a.new_value) for a in audits] == [
        ("result", "SUCCEEDED fetched=5 created=0 updated=0 removed=0"),
        ("result", "FAILED"),
    ]
    assert {a.event_class for a in audits} == {"SYSTEM_IMPORT"}
    assert manual.triggered_by == actor.id
    assert scheduled.triggered_by is None


def test_lock_held_returns_none(session, mel):
    assert tour_eoi_sync._LOCK.acquire(blocking=False)
    try:
        assert tour_eoi_sync.is_running() is True
        result = tour_eoi_sync.run_sync(
            session, trigger="MANUAL", fetch=transport_for(fixture_payload())
        )
        assert result is None
    finally:
        tour_eoi_sync._LOCK.release()
    assert tour_eoi_sync.is_running() is False
    assert session.exec(select(TourEoiSyncRun)).all() == []


def test_lock_released_after_failure(session, mel, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("x")

    monkeypatch.setattr(tour_eoi_sync, "_apply_snapshot", boom)
    assert _sync(session, fixture_payload()).status == "FAILED"
    assert tour_eoi_sync.is_running() is False
    assert run_lock_is_free()


# The timer's ``tour-eoi-sync`` command runs in its own process beside the API,
# so the run lock must hold across processes, not just threads.


@pytest.mark.regression
@pytest.mark.parametrize(
    "held_by", [run_lock_held_elsewhere, run_lock_held_by_another_process], ids=["fd", "process"]
)
def test_lock_file_held_elsewhere_returns_none(session, mel, held_by):
    with held_by():
        assert tour_eoi_sync.is_running() is True
        result = tour_eoi_sync.run_sync(
            session, trigger="SCHEDULED", fetch=transport_for(fixture_payload())
        )
        assert result is None
    assert tour_eoi_sync.is_running() is False
    assert session.exec(select(TourEoiSyncRun)).all() == []
    assert _rows(session) == {}


@pytest.mark.regression
def test_run_holds_the_lock_file_and_releases_it(session, mel):
    probes: list[bool] = []
    inner = transport_for(fixture_payload())

    def fetch(url, headers, timeout):
        probes.append(run_lock_is_free())
        probes.append(tour_eoi_sync.is_running())
        return inner(url, headers, timeout)

    assert _sync(session, fetch=fetch).status == "SUCCEEDED"
    assert probes == [False, True]
    assert tour_eoi_sync.lock_path().is_file()
    assert tour_eoi_sync.is_running() is False
    assert run_lock_is_free()


@pytest.mark.regression
def test_lock_file_released_when_an_error_escapes_the_run(session, mel, monkeypatch):
    def explode(*args, **kwargs):
        raise RuntimeError("could not record the run")

    monkeypatch.setattr(tour_eoi_sync, "_run_locked", explode)
    with pytest.raises(RuntimeError):
        tour_eoi_sync.run_sync(session, trigger="SCHEDULED")
    assert tour_eoi_sync.is_running() is False
    assert run_lock_is_free()


def test_lock_path_sits_beside_a_sqlite_database_file(tmp_path):
    database = tmp_path / "data" / "database.sqlite"
    assert tour_eoi_sync.lock_path_for(f"sqlite:///{database}") == (
        tmp_path / "data" / ".tour-eoi-sync.lock"
    )
    assert tour_eoi_sync.lock_path_for("sqlite:////data/database.sqlite") == Path(
        "/data/.tour-eoi-sync.lock"
    )


@pytest.mark.parametrize(
    "db_url", ["sqlite://", "sqlite:///:memory:", "mysql+pymysql://u:p@db.example.test/sims"]
)
def test_lock_path_falls_back_to_the_temp_dir(db_url):
    assert tour_eoi_sync.lock_path_for(db_url) == (
        Path(tempfile.gettempdir()) / ".tour-eoi-sync.lock"
    )


def test_lock_path_follows_the_configured_database(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "DB_URL", f"sqlite:///{tmp_path / 'sims.db'}")
    assert _CONFIGURED_LOCK_PATH() == tmp_path / ".tour-eoi-sync.lock"


def test_try_lock_raises_failures_other_than_contention(tmp_path):
    with pytest.raises(FileNotFoundError):
        file_lock.try_lock(tmp_path / "missing" / "x.lock")


def test_sync_history_counts_failures_since_last_success(session, mel):
    history = tour_eoi_sync.sync_history(session)
    assert (history.last_run, history.last_success_at, history.consecutive_failures) == (
        None,
        None,
        0,
    )
    _sync(session, fetch=transport_for({}, 500))
    ok = _sync(session, fixture_payload())
    _sync(session, fetch=transport_for({}, 500))
    last = _sync(session, fetch=transport_for({}, 500))

    history = tour_eoi_sync.sync_history(session)
    assert history.last_run.id == last.id
    assert history.last_attempt_at == last.started_at
    assert history.last_success_at == ok.finished_at
    assert history.consecutive_failures == 2
