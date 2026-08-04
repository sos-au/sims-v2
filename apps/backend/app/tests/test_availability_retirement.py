"""Plan 24 Packages 2–3 + AV-01 freeze — availability retirement evidence.

Package 2: operational API/UI/fixture/migrate writers fail closed; table retained.
Package 3: prove waitlist/rotation/tour/report/allocation selectors do not require
or infer sevadar weekday availability. AV-01: zero-writer, archive import-deny,
backup/recovery and schema inventory probes. Do not conflate with waitlist
``is_available`` / ``wednesday_available``.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from sqlalchemy import inspect, text
from sqlmodel import Session, select

from app import fixtures
from app.fixtures import seed_demo_data
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sevadar import SevadarAvailability
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.availability_retirement import (
    ARCHIVE_IMPORT_DENY_WRITERS,
    AVAILABILITY_RETIRED_DETAIL,
    assert_archive_import_denied,
    deny_availability_import,
)

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]

API = "/api/v1"
REPO_ROOT = Path(__file__).resolve().parents[4]
BACKEND_APP = REPO_ROOT / "apps" / "backend" / "app"

# Modules that may still mention the retired table for guard/archive/tests.
_ALLOWED_SEVADAR_AVAILABILITY_PATHS = {
    "models/sevadar.py",
    "services/availability_retirement.py",
    "api/routes/sevadars.py",
    "fixtures.py",
    "tests/test_availability_retirement.py",
    "tests/test_fixtures.py",
    "alembic/versions/0002_sevadar_availability.py",
    "alembic/versions/0003_skills_certs.py",
}

_CONSUMER_MODULES = [
    "api/routes/waitlist.py",
    "api/routes/rotation.py",
    "api/routes/tour.py",
    "api/routes/reports_allocation.py",
    "services/rotation_service.py",
    "services/tour_source.py",
    "services/allocation_report.py",
    "services/allocation_report_export.py",
    "services/seva_service.py",
    "services/seva_demand.py",
]


def _make_centre(session: Session) -> Centre:
    centre = Centre(name="Melbourne", code="MEL")
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _make_user(session: Session) -> User:
    user = User(username="avail-retire-admin", email="avail-retire-admin@sims.org.au")
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _assign(session: Session, user: User, centre_id: str) -> None:
    role_row = session.exec(
        select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)
    ).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def test_archive_table_remains_until_cleanup_migration(session: Session):
    """Schema drop waits on RETIREMENT_ACTIVE; table may still exist."""
    bind = session.get_bind()
    assert "sevadar_availability" in set(inspect(bind).get_table_names())
    assert SevadarAvailability.__tablename__ == "sevadar_availability"


def test_demo_fixtures_do_not_seed_availability_rows(session: Session):
    expected = fixtures.demo_expected_counts()
    assert expected["sevadar_availability"] == 0

    seed_demo_data(session)
    rows = session.exec(select(SevadarAvailability)).all()
    assert rows == []


def test_api_rejects_stale_availability_writes_and_omits_field(authz_client, session: Session):
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    rejected = authz_client.post(
        f"{API}/sevadars/register",
        json={
            "centre_id": centre.id,
            "first_name": "Avail",
            "last_name": "Probe",
            "gender": "F",
            "status": "ACTIVE",
            "availability": ["WED", "SUN"],
        },
    )
    assert rejected.status_code == 422, rejected.text
    assert AVAILABILITY_RETIRED_DETAIL in rejected.text

    created = authz_client.post(
        f"{API}/sevadars/register",
        json={
            "centre_id": centre.id,
            "first_name": "Avail",
            "last_name": "Ok",
            "gender": "F",
            "status": "ACTIVE",
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert "availability" not in body
    sevadar_id = body["id"]

    patch_rejected = authz_client.patch(
        f"{API}/sevadars/{sevadar_id}",
        json={"availability": ["FRI"]},
    )
    assert patch_rejected.status_code == 422, patch_rejected.text
    assert AVAILABILITY_RETIRED_DETAIL in patch_rejected.text

    detail = authz_client.get(f"{API}/sevadars/{sevadar_id}")
    assert detail.status_code == 200, detail.text
    assert "availability" not in detail.json()

    db_rows = session.execute(
        text("SELECT weekday FROM sevadar_availability WHERE sevadar_id = :sid"),
        {"sid": sevadar_id},
    ).fetchall()
    assert db_rows == []


def test_migrate_availability_script_denies_import():
    with pytest.raises(RuntimeError, match="availability import/write is denied"):
        deny_availability_import(writer="scripts/migrate_availability.py")

    migrate_script = (REPO_ROOT / "apps/backend/scripts/migrate_availability.py").read_text(
        encoding="utf-8"
    )
    assert "deny_availability_import" in migrate_script
    assert "INSERT INTO sevadar_availability" not in migrate_script


def test_frontend_profile_paths_no_longer_expose_availability_controls():
    operational = (REPO_ROOT / "apps/backend/fixtures/demo/operational.json").read_text(
        encoding="utf-8"
    )
    assert '"availability"' not in operational

    for relative in (
        "apps/frontend/src/app/(app)/sevadars/new/page.tsx",
        "apps/frontend/src/app/(app)/sevadars/[sevadarId]/edit/page.tsx",
        "apps/frontend/src/app/(app)/sevadars/[sevadarId]/page.tsx",
    ):
        text = (REPO_ROOT / relative).read_text(encoding="utf-8")
        assert "Weekly availability" not in text
        assert '"Availability"' not in text
        assert "availability:" not in text


def test_downstream_selectors_do_not_reference_sevadar_availability_table():
    """Package 3: consumers must not query or import weekday availability."""
    needles = (
        "sevadar_availability",
        "SevadarAvailability",
        "from app.models.sevadar import Weekday",
    )
    offenders: list[str] = []
    for relative in _CONSUMER_MODULES:
        path = BACKEND_APP / relative
        text = path.read_text(encoding="utf-8")
        for needle in needles:
            if needle in text:
                offenders.append(f"{relative}: {needle}")
    assert offenders == []


def test_app_tree_has_no_operational_sevadar_availability_imports():
    """Fail closed if a new module starts importing SevadarAvailability."""
    offenders: list[str] = []
    for path in BACKEND_APP.rglob("*.py"):
        relative = path.relative_to(BACKEND_APP).as_posix()
        if relative in _ALLOWED_SEVADAR_AVAILABILITY_PATHS:
            continue
        if "/alembic/versions/" in f"/{relative}" and relative.endswith(
            "0002_sevadar_availability.py"
        ):
            continue
        source = path.read_text(encoding="utf-8")
        if "SevadarAvailability" not in source and "sevadar_availability" not in source:
            continue
        # Allow string mentions only in comments? Still fail closed for table SQL.
        try:
            tree = ast.parse(source)
        except SyntaxError:
            offenders.append(relative)
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "app.models.sevadar":
                names = {alias.name for alias in node.names}
                if "SevadarAvailability" in names or "Weekday" in names:
                    offenders.append(f"{relative}: import {sorted(names)}")
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if "sevadar_availability" in node.value:
                    offenders.append(f"{relative}: SQL/string {node.value!r}")
    assert offenders == []


def test_av01_zero_writer_after_demo_seed(session: Session):
    """AV-01-02: normal seed paths leave zero availability writers/rows."""
    seed_demo_data(session)
    assert session.exec(select(SevadarAvailability)).all() == []
    sevadar_count = session.execute(text("SELECT COUNT(*) FROM sevadar")).scalar_one()
    sangat_count = session.execute(text("SELECT COUNT(*) FROM sangat")).scalar_one()
    assert sevadar_count > 0
    assert sangat_count > 0
    seed_demo_data(session)
    assert session.exec(select(SevadarAvailability)).all() == []


def test_av01_archive_import_deny_probe():
    """AV-01-02/12: historical archive/migrate writers fail closed."""
    for writer in ARCHIVE_IMPORT_DENY_WRITERS:
        with pytest.raises(RuntimeError, match="availability import/write is denied"):
            assert_archive_import_denied(writer=writer)

    legacy = (REPO_ROOT / "apps/backend/scripts/migrate_legacy.py").read_text(encoding="utf-8")
    assert "INSERT INTO sevadar_availability" not in legacy
    assert "Decision 028" in legacy

    with pytest.raises(ValueError, match="availability is retired"):
        fixtures.validate_operational_fixture_payload(
            {
                "schema_version": 1,
                "provenance": {"source": "synthetic", "production_data": False},
                "sangats": [
                    {
                        "key": "x",
                        "centre_code": "MEL",
                        "first_name": "X",
                        "email": "x@example.invalid",
                        "mobile": "+61491570006",
                    }
                ],
                "families": [],
                "event_types": [],
                "seva_areas": [],
                "events": [],
                "sevadars": [{"key": "x", "sangat_key": "x", "availability": ["SUN"]}],
                "seva_assignments": [],
                "waitlist_types": [],
                "waitlist_entries": [],
                "waitlist_contact_attempts": [],
                "rotation_cycles": [],
                "rotation_proposals": [],
            }
        )


def test_av01_backup_recovery_preserves_unrelated_counts(session: Session, tmp_path: Path):
    """AV-01 backup/recovery: wipe accidental availability without losing profile data."""
    import json

    from app.fixtures import seed_reference_data

    seed_reference_data(session)
    seed_demo_data(session)
    before = {
        "sevadar": session.execute(text("SELECT COUNT(*) FROM sevadar")).scalar_one(),
        "sangat": session.execute(text("SELECT COUNT(*) FROM sangat")).scalar_one(),
        "seva": session.execute(text("SELECT COUNT(*) FROM seva")).scalar_one(),
        "sevadar_availability": session.execute(
            text("SELECT COUNT(*) FROM sevadar_availability")
        ).scalar_one(),
    }
    assert before["sevadar_availability"] == 0
    assert before["sevadar"] > 0

    snapshot_path = tmp_path / "plan24-av01-count-snapshot.json"
    snapshot_path.write_text(json.dumps(before, sort_keys=True) + "\n", encoding="utf-8")

    sid = session.execute(text("SELECT id FROM sevadar LIMIT 1")).scalar_one()
    session.execute(
        text(
            "INSERT INTO sevadar_availability "
            "(id, sevadar_id, weekday, created_at, updated_at) "
            "VALUES ('av01-probe', :sid, 'SUN', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        ),
        {"sid": sid},
    )
    session.commit()
    assert session.execute(text("SELECT COUNT(*) FROM sevadar_availability")).scalar_one() == 1
    session.execute(text("DELETE FROM sevadar_availability"))
    session.commit()

    after = {
        "sevadar": session.execute(text("SELECT COUNT(*) FROM sevadar")).scalar_one(),
        "sangat": session.execute(text("SELECT COUNT(*) FROM sangat")).scalar_one(),
        "seva": session.execute(text("SELECT COUNT(*) FROM seva")).scalar_one(),
        "sevadar_availability": session.execute(
            text("SELECT COUNT(*) FROM sevadar_availability")
        ).scalar_one(),
    }
    assert after == before
    assert json.loads(snapshot_path.read_text(encoding="utf-8")) == before


def test_av01_schema_inventory_lists_archive_create_revision():
    """AV-01-12: schema retirement inventory for drop migration planning."""
    create_rev = (
        REPO_ROOT / "apps/backend/app/alembic/versions/0002_sevadar_availability.py"
    ).read_text(encoding="utf-8")
    assert "ARCHIVE EVIDENCE" in create_rev
    assert "sevadar_availability" in create_rev
    assert "create_table" in create_rev
    versions = REPO_ROOT / "apps/backend/app/alembic/versions"
    drop_candidates = [
        path.name
        for path in versions.glob("*.py")
        if "availability" in path.name.lower() and "drop" in path.name.lower()
    ]
    assert drop_candidates == []
