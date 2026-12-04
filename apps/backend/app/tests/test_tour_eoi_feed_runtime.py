"""A saved national feed drives the next timer tick, report and planning request."""

import pytest
from pydantic import SecretStr
from sqlmodel import select

from app.cli import _run_tour_eoi_sync
from app.core.config import settings
from app.models.role_enum import Role
from app.models.tour_eoi import TourEoiSubmission
from app.services.tour_allocation_candidates import candidates
from app.tests.tour_eoi_support import (
    API,
    KEY,
    configure,
    item,
    make_centre,
    make_sevadar,
    payload,
    route_fetch_through,
    transport_for,
    user_with,
)

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit, pytest.mark.regression]

BASE = f"{API}/tour-eoi"
URL = "https://feed.example.test"
NEW_KEY = "teoi_" + "R" * 43


@pytest.fixture
def setup(authz_client, session, monkeypatch):
    configure(monkeypatch, url=URL, key=KEY, enabled=False)
    monkeypatch.setattr(settings, "EOI_WRAPPING_SECRET", SecretStr("synthetic-test-wrap-" * 3))
    mel = make_centre(session)
    syd = make_centre(session, "SYD", "Sydney")
    authz_client.set_user(user_with(session, "planner@example.test", (Role.NATIONAL_ADMIN, None)))
    return mel, syd


def save(client, **changes):
    response = client.put(
        f"{BASE}/settings",
        json={
            "api_url": URL,
            **({} if changes.get("clear_api_key") else {"api_key": NEW_KEY}),
            "location_centres": [
                {"location": "sydney", "centre_code": "SYD"},
                {"location": "melbourne", "centre_code": "MEL"},
            ],
            "include_guests": True,
            "sync_enabled": True,
            "interval_minutes": 75,
            **changes,
        },
    )
    assert response.status_code == 200, response.text


def test_saved_feed_takes_effect_on_next_tick_and_guest_filter(
    authz_client, session, setup, monkeypatch
):
    assert "scheduled sync is disabled" in _run_tour_eoi_sync(session, force=False)
    save(authz_client)
    seen = []

    def fetch(url, headers, timeout):
        slug = url.rsplit("=", 1)[-1]
        assert url == f"{URL}/api/integrations/v1/allocation/submissions?location={slug}"
        assert headers["Authorization"] == f"Bearer {NEW_KEY}"
        seen.append(slug)
        guest = item(1, "", "") | {"identity_mode": "guest", "guest_name": "Sample Guest"}
        body = payload([guest] if slug == "sydney" else []) | {"location": slug}
        return transport_for(body)(url, headers, timeout)

    route_fetch_through(monkeypatch, fetch)
    assert "SUCCEEDED fetched=1" in _run_tour_eoi_sync(session, force=False)
    assert seen == ["sydney", "melbourne"]
    assert "not due until" in _run_tour_eoi_sync(session, force=False)
    status = authz_client.get(f"{BASE}/status").json()
    assert status["configured"] and status["enabled"] and status["interval_minutes"] == 75
    assert authz_client.get(f"{BASE}/sevadars").json()["centre"]["id"] == setup[1].id
    assert authz_client.get(f"{BASE}/allocation/sydney/setup").json()["guest_feed_enabled"]
    assert authz_client.get(f"{BASE}/allocation/sydney/guests").json()["total"] == 1
    assert [p.identity_mode for p in candidates(session, "sydney")] == ["guest"]

    # Turning off guests hides retained rows immediately; clearing the saved
    # key must never reactivate the still-valid environment key on a forced pull.
    save(authz_client, include_guests=False, clear_api_key=True, sync_enabled=False)
    assert "not configured" in _run_tour_eoi_sync(session, force=True)
    assert seen == ["sydney", "melbourne"]
    assert not authz_client.get(f"{BASE}/status").json()["configured"]
    assert authz_client.get(f"{BASE}/allocation/sydney/guests").json()["total"] == 0
    assert not candidates(session, "sydney")
    assert session.exec(select(TourEoiSubmission)).one().guest_name == "Sample Guest"


def test_report_and_manual_sync_permissions_use_saved_mapping(authz_client, session, setup):
    mel, syd = setup
    save(authz_client)
    authz_client.set_user(user_with(session, "local-mel@example.test", (Role.CENTRE_ADMIN, mel.id)))
    assert authz_client.get(f"{BASE}/status").status_code == 403
    authz_client.set_user(user_with(session, "local-syd@example.test", (Role.CENTRE_ADMIN, syd.id)))
    assert authz_client.get(f"{BASE}/coverage").json()["centre"]["id"] == syd.id
    assert authz_client.post(f"{BASE}/sync").status_code == 403


@pytest.mark.parametrize("code", ["SYD", "MEL"], ids=["inactive-primary", "inactive-secondary"])
def test_deactivated_mapping_prevents_partial_refresh(
    authz_client, session, setup, monkeypatch, code
):
    save(authz_client)
    centre = next(c for c in setup if c.code == code)
    centre.is_active = False
    session.add(centre)
    session.commit()

    seen = []
    route_fetch_through(monkeypatch, transport_for({}, seen=seen))
    response = authz_client.post(f"{BASE}/sync")
    assert response.status_code == 404
    assert response.json()["detail"] == f"Tour EOI centre {code} not found"
    assert (
        _run_tour_eoi_sync(session, force=False)
        == f"tour-eoi sync: FAILED Tour EOI centre {code} not found"
    )
    assert not seen
    if code == "SYD":
        for path in ("status", "sevadars", "coverage"):
            assert authz_client.get(f"{BASE}/{path}").status_code == 404


@pytest.mark.parametrize(
    "explicit", [False, True], ids=["legacy-single-site", "explicit-single-source"]
)
def test_unchanged_mapping_preserves_existing_v1_scope(
    authz_client, session, setup, monkeypatch, explicit
):
    # Historical single-site imports search legacy IDs across SIMS homes. A
    # configured source map deliberately scopes those IDs to the source home.
    mel_mapping = [{"location": "melbourne", "centre_code": "MEL"}]
    if explicit:
        monkeypatch.setattr(settings, "TOUR_EOI_LOCATION_CENTRES", "melbourne:MEL")
    elsewhere = make_sevadar(session, setup[1], 173, "Test", "Person")

    def fetch(url, headers, timeout):
        slug = url.rsplit("=", 1)[-1]
        body = payload([item(1, "173", "TP")] if slug == "melbourne" else []) | {"location": slug}
        return transport_for(body)(url, headers, timeout)

    route_fetch_through(monkeypatch, fetch)

    def linked_person():
        assert "SUCCEEDED" in _run_tour_eoi_sync(session, force=True)
        return session.exec(select(TourEoiSubmission)).one().sevadar_id

    expected = None if explicit else elsewhere.id
    assert linked_person() == expected
    save(authz_client, location_centres=mel_mapping)
    assert linked_person() == expected
    save(authz_client)  # Sydney has now joined this feed, so v1 IDs are source-local.
    assert linked_person() is None
    save(authz_client, location_centres=mel_mapping)
    assert linked_person() is None  # removing a source never restores global legacy matching
