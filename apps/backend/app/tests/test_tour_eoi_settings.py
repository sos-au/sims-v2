"""National feed configuration: real request schemas, role grants and protected persistence."""

import json
import stat
from datetime import timedelta

import pytest
from pydantic import SecretStr
from sqlmodel import Session, create_engine, select

from app.core.config import settings
from app.core.time import utc_now
from app.models.audit_log import AuditLog
from app.models.role_enum import Role
from app.models.tour_eoi_settings import TourEoiFeedSettings
from app.models.user import UserCentreRole
from app.services import tour_eoi_credentials, tour_eoi_settings
from app.tests.tour_eoi_support import API, KEY, URL, configure, make_centre, user_with

pytestmark = [pytest.mark.unit, pytest.mark.security]
ROUTE = f"{API}/tour-eoi/settings"
NEW_KEY = "teoi_" + "B" * 43
OFFICIAL = tour_eoi_settings.CANONICAL_ORIGIN


def body(**changes):
    return {
        "api_url": URL,
        "location_centres": [{"location": "Melbourne", "centre_code": "mel"}],
        "include_guests": False,
        "sync_enabled": False,
        "interval_minutes": 90,
        **changes,
    }


@pytest.fixture(autouse=True)
def _deployment(monkeypatch):
    configure(monkeypatch)
    monkeypatch.setattr(settings, "EOI_WRAPPING_SECRET", SecretStr("test deployment secret " * 3))


@pytest.fixture
def admin(authz_client, session):
    make_centre(session)
    authz_client.set_user(user_with(session, "admin@example.test", (Role.NATIONAL_ADMIN, None)))
    return authz_client


@pytest.mark.authorisation_unit
@pytest.mark.parametrize(
    "grants",
    [
        [(Role.CENTRE_ADMIN, True)],
        [(Role.NATIONAL_VIEWER, False), (Role.CENTRE_ADMIN, True)],
        [(Role.NATIONAL_ADMIN, True)],
        [],
    ],
)
def test_settings_require_a_nationally_scoped_admin_assignment(authz_client, session, grants):
    centre = make_centre(session)
    user = user_with(
        session, "rbac@example.test", *((r, centre.id if scoped else None) for r, scoped in grants)
    )
    authz_client.set_user(user)
    assert authz_client.get(ROUTE).status_code == 403
    assert authz_client.put(ROUTE, json=body()).status_code == 403
    assert session.get(TourEoiFeedSettings, 1) is None


@pytest.mark.authorisation_unit
@pytest.mark.parametrize("field", ["revoked_at", "expires_at", "valid_from"])
def test_stale_or_future_admin_assignment_cannot_read_or_write(admin, session, field):
    grant = session.exec(select(UserCentreRole)).one()
    setattr(grant, field, utc_now() + timedelta(days=1 if field == "valid_from" else -1))
    session.add(grant)
    session.commit()
    assert admin.get(ROUTE).status_code == 403
    assert admin.put(ROUTE, json=body()).status_code == 403


def test_deployment_then_database_across_sessions_and_credential_lifecycle(
    admin, session, monkeypatch, caplog
):
    initial = admin.get(ROUTE).json()
    assert initial["source"] == "deployment" and initial["has_api_key"]
    assert initial["revision"] == 0
    assert initial["api_url"] == URL and "api_key" not in initial
    response = admin.put(ROUTE, json=body(include_guests=True, sync_enabled=True))
    assert response.status_code == 200, response.text
    assert response.json() == {
        "revision": 1,
        "api_url": URL,
        "source": "database",
        "has_api_key": True,
        "location_centres": [{"location": "melbourne", "centre_code": "MEL"}],
        "include_guests": True,
        "sync_enabled": True,
        "interval_minutes": 90,
    }
    ciphertext = session.get(TourEoiFeedSettings, 1).encrypted_key
    assert ciphertext and KEY not in ciphertext
    monkeypatch.setattr(settings, "TOUR_EOI_API_KEY", "")
    with Session(session.get_bind()) as restarted:
        snapshot = tour_eoi_settings.effective_settings(restarted)
        assert snapshot.tour_eoi_api_key == KEY and snapshot.TOUR_EOI_INCLUDE_GUESTS
        assert snapshot.tour_eoi_configured and snapshot.tour_eoi_sync_enabled
    assert admin.put(ROUTE, json=body()).status_code == 200
    assert session.get(TourEoiFeedSettings, 1).encrypted_key == ciphertext
    assert admin.put(ROUTE, json=body(api_key=NEW_KEY)).status_code == 200
    assert tour_eoi_settings.effective_settings(session).tour_eoi_api_key == NEW_KEY
    assert admin.put(ROUTE, json=body(clear_api_key=True)).json()["has_api_key"] is False
    monkeypatch.setattr(settings, "TOUR_EOI_API_KEY", KEY)
    assert not tour_eoi_settings.effective_settings(session).tour_eoi_api_key
    assert "api_key" not in admin.get(ROUTE).json()
    events = session.exec(
        select(AuditLog).where(AuditLog.action == "tour_eoi.settings_update")
    ).all()
    assert len(events) == 4 and all(row.created_by for row in events)
    evidence = json.dumps([r.model_dump(mode="json") for r in events]) + response.text + caplog.text
    assert KEY not in evidence and NEW_KEY not in evidence and ciphertext not in evidence


@pytest.mark.parametrize(
    "changes",
    [
        {"api_url": "https://untrusted.example.test", "api_key": NEW_KEY},
        {"api_url": OFFICIAL + "/other", "api_key": NEW_KEY},
        {"api_url": OFFICIAL + "/?key=" + NEW_KEY},
        {"api_url": "https://" + NEW_KEY + "@tour-eoi.azurewebsites.net"},
        {"api_url": OFFICIAL + "#fragment"},
        {"api_url": "http://127.0.0.1"},
        {"api_key": None},
        {"api_key": "not-a-well-formed-key"},
        {"api_key": NEW_KEY, "clear_api_key": True},
        {"api_key": [NEW_KEY]},
        {"api_key": NEW_KEY, "unknown": NEW_KEY},
        {"interval_minutes": 14},
        {"interval_minutes": 1441},
        {"include_guests": "true"},
        {"location_centres": []},
        {"location_centres": [{"location": "melbourne", "centre_code": "UNKNOWN"}]},
        {"location_centres": [{"location": "a,b", "centre_code": "MEL"}]},
        {"location_centres": [{"location": s, "centre_code": "MEL"} for s in ["mel", "MEL"]]},
        {"clear_api_key": True, "sync_enabled": True},
    ],
)
def test_rejects_invalid_changes_without_persisting_or_reflecting_secrets(admin, session, changes):
    response = admin.put(ROUTE, json=body(**changes))
    assert response.status_code == 422 and KEY not in response.text and NEW_KEY not in response.text
    assert session.get(TourEoiFeedSettings, 1) is None


def test_changed_destination_never_inherits_stored_or_deployment_credential(admin, session):
    for _ in range(2):
        assert admin.put(ROUTE, json=body(api_url=OFFICIAL)).status_code == 422
        assert admin.put(ROUTE, json=body(api_url=OFFICIAL, api_key=KEY)).status_code == 422
        assert admin.put(ROUTE, json=body()).status_code == 200
    assert admin.put(ROUTE, json=body(api_url=OFFICIAL, api_key=NEW_KEY)).status_code == 200
    effective = tour_eoi_settings.effective_settings(session)
    assert (effective.tour_eoi_api_url, effective.tour_eoi_api_key) == (OFFICIAL, NEW_KEY)
    assert admin.put(ROUTE, json=body(clear_api_key=True)).status_code == 200
    assert not tour_eoi_settings.effective_settings(session).tour_eoi_api_key


def test_stale_editor_cannot_overwrite_a_newer_configuration(admin, session):
    revision = admin.get(ROUTE).json()["revision"]
    first = admin.put(ROUTE, json=body(expected_revision=revision, interval_minutes=75))
    assert first.status_code == 200 and first.json()["revision"] == 1
    assert (
        admin.put(ROUTE, json=body(expected_revision=revision, clear_api_key=True)).status_code
        == 409
    )
    assert admin.get(ROUTE).json() == first.json()
    second = admin.put(ROUTE, json=body(expected_revision=1, interval_minutes=76))
    assert second.status_code == 200 and second.json()["revision"] == 2
    assert admin.put(ROUTE, json=body(expected_revision=1, clear_api_key=True)).status_code == 409
    assert admin.get(ROUTE).json() == second.json()
    assert tour_eoi_settings.effective_settings(session).tour_eoi_api_key == KEY


def test_saved_map_legacy_mode_and_custom_endpoint_survive_removal_of_deployment_config(
    admin, session, monkeypatch
):
    assert admin.put(ROUTE, json=body()).status_code == 200
    monkeypatch.setattr(settings, "TOUR_EOI_API_URL", "")
    monkeypatch.setattr(settings, "TOUR_EOI_API_KEY", "")
    monkeypatch.setattr(settings, "TOUR_EOI_LOCATION_CENTRES", "adelaide:ADL")
    monkeypatch.setattr(settings, "TOUR_EOI_LOCATION", "perth")
    monkeypatch.setattr(settings, "TOUR_EOI_CENTRE_CODE", "PER")
    assert admin.get(ROUTE).json()["api_url"] == URL
    effective = tour_eoi_settings.effective_settings(session)
    assert effective.tour_eoi_configured and effective.tour_eoi_api_key == KEY
    assert effective.tour_eoi_location_centres == (("melbourne", "MEL"),)
    assert (effective.tour_eoi_location, effective.tour_eoi_centre_code) == ("melbourne", "MEL")
    assert not effective.tour_eoi_scope_legacy
    assert admin.put(ROUTE, json=body(interval_minutes=70)).status_code == 200
    # A new source opts into per-home matching. Merely editing settings does not.
    new_map = [{"location": "melbourne-east", "centre_code": "MEL"}]
    assert admin.put(ROUTE, json=body(location_centres=new_map)).status_code == 200
    assert tour_eoi_settings.effective_settings(session).tour_eoi_scope_legacy
    assert admin.put(ROUTE, json=body(clear_api_key=True)).status_code == 200
    assert not tour_eoi_settings.effective_settings(session).tour_eoi_api_key


def test_unreadable_saved_credential_can_be_replaced_or_cleared(admin, session, monkeypatch):
    assert admin.put(ROUTE, json=body()).status_code == 200
    monkeypatch.setattr(settings, "EOI_WRAPPING_SECRET", SecretStr("changed secret material " * 3))
    assert not tour_eoi_settings.effective_settings(session).tour_eoi_configured
    assert admin.get(ROUTE).json()["has_api_key"] is True  # stored, not necessarily usable
    assert admin.put(ROUTE, json=body()).status_code == 422
    assert admin.put(ROUTE, json=body(api_key=NEW_KEY)).status_code == 200
    assert tour_eoi_settings.effective_settings(session).tour_eoi_api_key == NEW_KEY
    assert not admin.put(ROUTE, json=body(clear_api_key=True)).json()["has_api_key"]


def test_file_key_is_private_durable_and_never_regenerated_during_a_read(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "EOI_WRAPPING_SECRET", SecretStr(""))
    engine = create_engine(f"sqlite:///{tmp_path / 'synthetic.db'}")
    path = tmp_path / ".tour-eoi-wrapping-key"
    try:
        with Session(engine) as writer:
            encrypted = tour_eoi_credentials.protect(writer, URL, KEY)
            assert stat.S_IMODE(path.stat().st_mode) == 0o600 and path.stat().st_size == 32
        with Session(engine) as restarted:
            assert tour_eoi_credentials.recover(restarted, URL, encrypted) == KEY
            assert not tour_eoi_credentials.recover(restarted, OFFICIAL, encrypted)
            path.rename(tmp_path / "retained")
            assert not tour_eoi_credentials.recover(restarted, URL, encrypted)
            assert not path.exists()
    finally:
        engine.dispose()
