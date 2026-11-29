"""Tour EOI API: role matrix, EOI-centre scoping, status/sync responses,
cooldown / lock / unconfigured handling, audit, and Z-suffixed timestamps."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlmodel import select

from app.core.config import settings
from app.core.time import utc_now
from app.models.audit_log import AuditLog
from app.models.role_enum import ROLE_PERMISSIONS, Role, permission_id, role_id
from app.models.sevadar import SevadarStatus
from app.models.tour_eoi import TourEoiSubmission, TourEoiSyncRun
from app.models.user import RolePermission
from app.services import tour_eoi_sync
from app.services.auth import get_effective_access
from app.tests.tour_eoi_support import (
    API,
    configure,
    fixture_payload,
    make_centre,
    make_sevadar,
    route_fetch_through,
    run_lock_held_by_another_process,
    run_lock_held_elsewhere,
    run_lock_is_free,
    transport_for,
    user_with,
)

pytestmark = pytest.mark.unit

LIST = f"{API}/tour-eoi/sevadars"
COVERAGE = f"{API}/tour-eoi/coverage"
STATUS = f"{API}/tour-eoi/status"
SYNC = f"{API}/tour-eoi/sync"


@pytest.fixture(autouse=True)
def _configured(monkeypatch):
    configure(monkeypatch)
    route_fetch_through(monkeypatch, transport_for(fixture_payload()))


@pytest.fixture
def centres(session):
    return make_centre(session, "MEL", "Melbourne"), make_centre(session, "SYD", "Sydney")


def _seed(session, mel):
    """Sync the golden fixture with 4521 -> a MEL sevadar."""
    make_sevadar(session, mel, 4521, "Raj", "Kumar")
    run = tour_eoi_sync.run_sync(
        session, trigger="SCHEDULED", fetch=transport_for(fixture_payload())
    )
    assert run is not None and run.status == "SUCCEEDED", run and run.error
    # Keep the manual-refresh cooldown out of the way of later POSTs.
    run.started_at = run.finished_at = utc_now() - timedelta(minutes=5)
    session.add(run)
    session.commit()
    return run


def _ends_with_z(value):
    return isinstance(value, str) and value.endswith("Z")


# ---------------------------------------------------------------------------
# Role matrix
# ---------------------------------------------------------------------------


@pytest.mark.authorisation_unit
def test_role_matrix_tour_eoi_permissions(session, centres):
    mel, _ = centres
    expected = {
        Role.NATIONAL_ADMIN: {"tour_eoi.read", "tour_eoi.sync", "tour_eoi.allocate"},
        Role.NATIONAL_VIEWER: {"tour_eoi.read"},
        Role.CENTRE_ADMIN: {"tour_eoi.read", "tour_eoi.sync"},
        Role.COORDINATOR: {"tour_eoi.read"},
        Role.TOUR_COORDINATOR: {"tour_eoi.read", "tour_eoi.allocate"},
        Role.VIEWER: {"tour_eoi.read"},
    }
    for role, perms in expected.items():
        assert {p for p in ROLE_PERMISSIONS[role] if p.startswith("tour_eoi.")} == perms, role
        # ...and the seeded rows resolve to the same effective set.
        user = user_with(session, f"{role.value.lower()}@sims.org.au", (role, mel.id))
        access = get_effective_access(session, user.id)
        scope = None if role in (Role.NATIONAL_ADMIN, Role.NATIONAL_VIEWER) else mel.id
        got = {p for p in access.permissions_for(scope) if p.startswith("tour_eoi.")}
        assert got == perms, role


# ---------------------------------------------------------------------------
# RBAC on the endpoints
# ---------------------------------------------------------------------------


@pytest.mark.authorisation_unit
@pytest.mark.parametrize(
    "grants, read, sync",
    [
        pytest.param([(Role.VIEWER, "MEL")], 200, 403, id="viewer-mel"),
        pytest.param([(Role.COORDINATOR, "MEL")], 200, 403, id="coordinator-mel"),
        pytest.param([(Role.CENTRE_ADMIN, "MEL")], 200, 200, id="centre-admin-mel"),
        pytest.param([(Role.CENTRE_ADMIN, "SYD")], 403, 403, id="centre-admin-syd"),
        pytest.param([(Role.NATIONAL_VIEWER, None)], 200, 403, id="national-viewer"),
        pytest.param([(Role.NATIONAL_ADMIN, None)], 200, 200, id="national-admin"),
        pytest.param([(Role.VIEWER, None)], 403, 403, id="unscoped-viewer"),
        pytest.param(
            [(Role.VIEWER, "MEL"), (Role.CENTRE_ADMIN, "SYD")],
            200,
            403,
            id="permission-for-eoi-centre-without-national-admin",
        ),
    ],
)
def test_endpoint_rbac(authz_client, session, centres, grants, read, sync):
    mel, syd = centres
    ids = {"MEL": mel.id, "SYD": syd.id, None: None}
    authz_client.set_user(user_with(session, "rbac@sims.org.au", *[(r, ids[c]) for r, c in grants]))

    assert authz_client.get(LIST).status_code == read
    assert authz_client.get(COVERAGE).status_code == read
    assert authz_client.get(STATUS).status_code == read
    resp = authz_client.post(SYNC)
    assert resp.status_code == sync, resp.text
    if sync == 200:
        assert resp.json()["status"] == "SUCCEEDED"


@pytest.mark.authorisation_unit
@pytest.mark.parametrize(
    "permission, method, urls",
    [
        ("tour_eoi.read", "get", [LIST, COVERAGE, STATUS]),
        ("tour_eoi.sync", "post", [SYNC]),
    ],
)
def test_national_admin_also_requires_tour_eoi_permission(
    authz_client, session, centres, permission, method, urls
):
    authz_client.set_user(
        user_with(session, "restricted-admin@sims.org.au", (Role.NATIONAL_ADMIN, None))
    )
    mapping = session.exec(
        select(RolePermission).where(
            RolePermission.role_id == role_id(Role.NATIONAL_ADMIN),
            RolePermission.permission_id == permission_id(permission),
        )
    ).one()
    session.delete(mapping)
    session.commit()

    for url in urls:
        assert getattr(authz_client, method)(url).status_code == 403


def test_missing_eoi_centre_is_404(authz_client, session):
    make_centre(session, "SYD", "Sydney")
    authz_client.set_user(user_with(session, "a6@sims.org.au", (Role.NATIONAL_ADMIN, None)))
    for method, url in (("get", LIST), ("get", COVERAGE), ("get", STATUS), ("post", SYNC)):
        resp = getattr(authz_client, method)(url)
        assert resp.status_code == 404, url
        assert resp.json()["detail"] == "Tour EOI centre MEL not found"


@pytest.mark.authorisation_unit
def test_tour_coordinator_report_uses_assigned_host_not_first_feed(
    authz_client, session, centres, monkeypatch
):
    mel, syd = centres
    monkeypatch.setattr(settings, "TOUR_EOI_LOCATION_CENTRES", "melbourne:MEL,sydney:SYD")
    for slug, centre in (("melbourne", mel), ("sydney", syd)):
        applicant = make_sevadar(
            session, centre, 100, slug.title(), "Applicant", status=SevadarStatus.ACTIVE
        )
        make_sevadar(session, centre, 101, "Not", "Submitted", status=SevadarStatus.ACTIVE)
        session.add(
            TourEoiSubmission(
                remote_id=f"{slug}-response",
                form_id=slug,
                centre_id=centre.id,
                location_slug=slug,
                sevadar_id=applicant.id,
                external_reference_id="100",
                initials="A.",
                match_status="MATCHED",
                remote_submitted_at=utc_now(),
                remote_updated_at=utc_now(),
            )
        )
        session.commit()
    authz_client.set_user(user_with(session, "tour@sims.org.au", (Role.TOUR_COORDINATOR, syd.id)))
    for params in ({}, {"host": "sydney"}):
        result = authz_client.get(LIST, params=params)
        assert result.status_code == 200, result.text
        body = result.json()
        assert body["centre"]["id"] == syd.id
        assert [row["display_name"] for row in body["items"]] == ["Sydney Applicant"]
        assert body["items"][0]["sevadar_id"] is None
        assert body["items"][0]["attendance_12m"] is None
        assert authz_client.get(COVERAGE, params=params).json()["centre"]["id"] == syd.id
        assert authz_client.get(STATUS, params=params).status_code == 200
    for url in (LIST, COVERAGE, STATUS):
        assert authz_client.get(url, params={"host": "melbourne"}).status_code == 403
    assert authz_client.post(SYNC).status_code == 403
    assert authz_client.get(f"{API}/tour-eoi/settings").status_code == 403
    monkeypatch.setattr(settings, "TOUR_EOI_LOCATION_CENTRES", "melbourne:SYD,sydney:SYD")
    for params in ({}, {"host": "melbourne"}, {"host": "sydney"}):
        assert authz_client.get(LIST, params=params).status_code == 403


def test_national_refresh_requires_sync_access_to_each_source(
    authz_client, session, centres, monkeypatch
):
    mel, _ = centres
    monkeypatch.setattr(settings, "TOUR_EOI_LOCATION_CENTRES", "melbourne:MEL,sydney:SYD")
    authz_client.set_user(user_with(session, "local@sims.org.au", (Role.CENTRE_ADMIN, mel.id)))
    assert authz_client.post(SYNC).status_code == 403


def test_unconfigured_additional_centre_does_not_hide_primary_and_is_named_on_sync(
    authz_client, session, centres, monkeypatch
):
    monkeypatch.setattr(settings, "TOUR_EOI_LOCATION_CENTRES", "melbourne:MEL,perth:PER")
    authz_client.set_user(
        user_with(session, "national-sync@sims.org.au", (Role.NATIONAL_ADMIN, None))
    )
    assert authz_client.get(LIST).status_code == 200
    resp = authz_client.post(SYNC)
    assert resp.status_code == 404 and resp.json()["detail"] == "Tour EOI centre PER not found"


def test_configured_centre_code_selects_the_eoi_centre(authz_client, session, centres, monkeypatch):
    _, syd = centres
    monkeypatch.setattr(settings, "TOUR_EOI_CENTRE_CODE", "syd")
    authz_client.set_user(user_with(session, "syd@sims.org.au", (Role.NATIONAL_ADMIN, None)))
    body = authz_client.get(LIST).json()
    assert body["centre"] == {"id": syd.id, "name": "Sydney"}


# ---------------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------------


def test_status_never_synced(authz_client, session, centres, monkeypatch):
    authz_client.set_user(user_with(session, "s@sims.org.au", (Role.NATIONAL_ADMIN, None)))
    monkeypatch.setattr(settings, "TOUR_EOI_INTERVAL_MINUTES", 120)

    body = authz_client.get(STATUS).json()
    assert body == {
        "configured": True,
        "enabled": False,
        "interval_minutes": 120,
        "running": False,
        "last_run": None,
        "last_success_at": None,
        "consecutive_failures": 0,
        "stale": True,  # configured but never succeeded
        "next_due_at": None,
    }

    configure(monkeypatch, key="")
    body = authz_client.get(STATUS).json()
    assert (body["configured"], body["stale"]) == (False, False)


def test_status_after_runs(authz_client, session, centres, monkeypatch):
    mel, _ = centres
    configure(monkeypatch, enabled=True)
    authz_client.set_user(user_with(session, "s2@sims.org.au", (Role.NATIONAL_ADMIN, None)))
    ok = _seed(session, mel)
    failed = tour_eoi_sync.run_sync(
        session, trigger="SCHEDULED", fetch=transport_for({}, status_code=500)
    )
    assert failed is not None

    body = authz_client.get(STATUS).json()
    assert body["enabled"] is True
    assert body["last_run"]["id"] == failed.id
    assert body["last_run"]["status"] == "FAILED"
    assert body["last_run"]["trigger"] == "SCHEDULED"
    assert body["last_run"]["error"] == "tour-eoi returned HTTP 500"
    assert body["consecutive_failures"] == 1
    assert body["stale"] is False
    assert body["last_success_at"] == ok.finished_at.replace(tzinfo=None).isoformat() + "Z"
    assert _ends_with_z(body["last_run"]["started_at"])
    assert _ends_with_z(body["last_run"]["finished_at"])
    assert _ends_with_z(body["next_due_at"])

    # Last success older than 2x the interval -> stale.
    ok.finished_at = ok.started_at = utc_now() - timedelta(minutes=2 * 180 + 1)
    session.add(ok)
    session.commit()
    assert authz_client.get(STATUS).json()["stale"] is True


def test_status_reports_running(authz_client, session, centres):
    authz_client.set_user(user_with(session, "s3@sims.org.au", (Role.NATIONAL_ADMIN, None)))
    assert tour_eoi_sync._LOCK.acquire(blocking=False)
    try:
        assert authz_client.get(STATUS).json()["running"] is True
    finally:
        tour_eoi_sync._LOCK.release()
    assert authz_client.get(STATUS).json()["running"] is False


# ---------------------------------------------------------------------------
# Manual sync
# ---------------------------------------------------------------------------


def test_manual_sync_returns_run_and_audits(authz_client, session, centres):
    mel, _ = centres
    admin = user_with(session, "a@sims.org.au", (Role.NATIONAL_ADMIN, None))
    authz_client.set_user(admin)

    resp = authz_client.post(SYNC)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert (body["status"], body["fetched"], body["created"]) == ("SUCCEEDED", 5, 5)
    assert body["trigger"] == "MANUAL"
    assert _ends_with_z(body["started_at"]) and _ends_with_z(body["finished_at"])
    run = session.get(TourEoiSyncRun, body["id"])
    assert run.triggered_by == admin.id
    audit = session.exec(select(AuditLog).where(AuditLog.entity_id == body["id"])).one()
    assert (audit.action, audit.created_by, audit.centre_id) == (
        "tour_eoi.sync_manual",
        admin.id,
        mel.id,
    )
    assert authz_client.get(LIST).json()["counts"]["submitted"] == 5


def test_manual_sync_failure_is_still_200(authz_client, session, centres, monkeypatch):
    route_fetch_through(monkeypatch, transport_for({"detail": "Invalid API key"}, 401))
    authz_client.set_user(user_with(session, "a2@sims.org.au", (Role.NATIONAL_ADMIN, None)))

    resp = authz_client.post(SYNC)

    assert resp.status_code == 200
    assert resp.json()["status"] == "FAILED"
    assert resp.json()["error"] == "tour-eoi returned HTTP 401: Invalid API key"


def test_manual_sync_unconfigured_is_503(authz_client, session, centres, monkeypatch):
    configure(monkeypatch, url="")
    authz_client.set_user(user_with(session, "a3@sims.org.au", (Role.NATIONAL_ADMIN, None)))
    resp = authz_client.post(SYNC)
    assert resp.status_code == 503
    assert resp.json()["detail"] == "Tour EOI integration is not configured"
    assert session.exec(select(TourEoiSyncRun)).all() == []


def test_manual_sync_cooldown_is_429(authz_client, session, centres):
    authz_client.set_user(user_with(session, "a4@sims.org.au", (Role.NATIONAL_ADMIN, None)))
    assert authz_client.post(SYNC).status_code == 200

    resp = authz_client.post(SYNC)  # a run started < 60 s ago

    assert resp.status_code == 429
    assert resp.json()["detail"] == "Please wait a minute before refreshing again"
    assert resp.headers["Retry-After"] == "60"
    assert len(session.exec(select(TourEoiSyncRun)).all()) == 1


def test_manual_sync_while_running_is_409(authz_client, session, centres):
    authz_client.set_user(user_with(session, "a5@sims.org.au", (Role.NATIONAL_ADMIN, None)))
    assert tour_eoi_sync._LOCK.acquire(blocking=False)
    try:
        resp = authz_client.post(SYNC)
    finally:
        tour_eoi_sync._LOCK.release()
    assert resp.status_code == 409
    assert resp.json()["detail"] == "A sync is already running"


# A scheduled run is the timer's ``tour-eoi-sync`` command in its own process.


@pytest.mark.regression
@pytest.mark.parametrize(
    "held_by", [run_lock_held_elsewhere, run_lock_held_by_another_process], ids=["fd", "process"]
)
def test_run_in_another_process_is_reported_and_blocks_manual_sync(
    authz_client, session, centres, held_by
):
    authz_client.set_user(user_with(session, "a6@sims.org.au", (Role.NATIONAL_ADMIN, None)))
    with held_by():
        assert authz_client.get(STATUS).json()["running"] is True
        resp = authz_client.post(SYNC)
    assert resp.status_code == 409
    assert resp.json()["detail"] == "A sync is already running"
    assert session.exec(select(TourEoiSyncRun)).all() == []
    assert authz_client.get(STATUS).json()["running"] is False


@pytest.mark.regression
def test_manual_sync_releases_the_run_lock(authz_client, session, centres, monkeypatch):
    authz_client.set_user(user_with(session, "a7@sims.org.au", (Role.NATIONAL_ADMIN, None)))
    assert authz_client.post(SYNC).json()["status"] == "SUCCEEDED"
    assert run_lock_is_free()

    route_fetch_through(monkeypatch, transport_for({}, 500))
    for run in session.exec(select(TourEoiSyncRun)).all():
        run.started_at = utc_now() - timedelta(minutes=5)  # past the cooldown
        session.add(run)
    session.commit()
    assert authz_client.post(SYNC).json()["status"] == "FAILED"
    assert run_lock_is_free()
    assert authz_client.get(STATUS).json()["running"] is False
