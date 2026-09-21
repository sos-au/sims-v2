"""Plan 24 — availability retirement after RETIREMENT_ACTIVE (fail closed + drop).

Asserts operational paths deny weekday availability and that
``sevadar_availability`` is removed by Alembic ``0056_drop_sevadar_availability``.
Do not conflate with waitlist ``is_available`` / ``wednesday_available``.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest
from sqlalchemy import event, inspect, text
from sqlmodel import Session, create_engine, select

from app import fixtures
from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.fixtures import seed_demo_data, seed_reference_data
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.availability_retirement import (
    ARCHIVE_IMPORT_DENY_WRITERS,
    AVAILABILITY_RETIRED_DETAIL,
    assert_archive_import_denied,
    deny_availability_import,
)
from app.tests.conftest import _run_migrations

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]

API = "/api/v1"
REPO_ROOT = Path(__file__).resolve().parents[4]
BACKEND_APP = REPO_ROOT / "apps" / "backend" / "app"

_ALLOWED_SEVADAR_AVAILABILITY_PATHS = {
    "services/availability_retirement.py",
    "api/routes/sevadars.py",
    "fixtures.py",
    "tests/test_availability_retirement.py",
    "alembic/versions/0002_sevadar_availability.py",
    "alembic/versions/0003_skills_certs.py",
    "alembic/versions/0056_drop_sevadar_availability.py",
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
    centre = Centre(name="Melbourne", code="MEL", state="VIC")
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


def test_sevadar_availability_table_dropped_after_cleanup_migration(migrated_session: Session):
    """RETIREMENT_ACTIVE forward migration removes the table."""
    bind = migrated_session.get_bind()
    assert "sevadar_availability" not in set(inspect(bind).get_table_names())


def test_drop_migration_refuses_unreconciled_rows(tmp_path: Path):
    db_url = f"sqlite:///{tmp_path / 'availability-retirement.db'}"
    _run_migrations(db_url, "0055_login_throttle")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with engine.begin() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        connection.execute(
            text(
                "INSERT INTO sevadar_availability "
                "(id, sevadar_id, weekday, created_at, updated_at) "
                "VALUES ('availability-row', 'unreconciled-sevadar', 'MON', "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            )
        )
    engine.dispose()

    with pytest.raises(RuntimeError, match="require reconciliation"):
        _run_migrations(db_url)


def test_demo_fixtures_do_not_expect_availability_rows(session: Session):
    expected = fixtures.demo_expected_counts()
    assert "sevadar_availability" not in expected
    seed_demo_data(session)
    assert session.execute(text("SELECT COUNT(*) FROM sevadar")).scalar_one() > 0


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
            "gender": "FEMALE",
            "status": "Pipeline",
            "suburb": "Carlton",
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert "availability" not in body

    patch_rejected = authz_client.patch(
        f"{API}/sevadars/{body['id']}",
        json={"availability": ["FRI"]},
    )
    assert patch_rejected.status_code == 422, patch_rejected.text
    assert AVAILABILITY_RETIRED_DETAIL in patch_rejected.text

    detail = authz_client.get(f"{API}/sevadars/{body['id']}")
    assert detail.status_code == 200, detail.text
    assert "availability" not in detail.json()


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
    offenders: list[str] = []
    for path in BACKEND_APP.rglob("*.py"):
        relative = path.relative_to(BACKEND_APP).as_posix()
        if relative in _ALLOWED_SEVADAR_AVAILABILITY_PATHS or relative.startswith(
            "legacy_migration/"
        ):
            # Migration readers intentionally name retired source tables.
            continue
        source = path.read_text(encoding="utf-8")
        if "SevadarAvailability" not in source and "sevadar_availability" not in source:
            continue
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
                value = node.value
                if "sevadar_availability" not in value:
                    continue
                # Allow Alembic revision ids / labels that mention the retired table.
                if value.startswith("0056_") or value.startswith("0002_"):
                    continue
                offenders.append(f"{relative}: SQL/string {value!r}")
    assert offenders == []


def test_av01_archive_import_deny_probe():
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


def test_av01_backup_recovery_preserves_unrelated_counts_after_drop(
    migrated_session: Session, tmp_path: Path
):
    """After drop, seed and snapshot unrelated counts; table stays absent."""
    seed_reference_data(migrated_session)
    seed_demo_data(migrated_session)
    bind = migrated_session.get_bind()
    assert "sevadar_availability" not in set(inspect(bind).get_table_names())

    before = {
        "sevadar": migrated_session.execute(text("SELECT COUNT(*) FROM sevadar")).scalar_one(),
        "sangat": migrated_session.execute(text("SELECT COUNT(*) FROM sangat")).scalar_one(),
        "seva": migrated_session.execute(text("SELECT COUNT(*) FROM seva")).scalar_one(),
    }
    assert before["sevadar"] > 0
    snapshot_path = tmp_path / "plan24-post-drop-count-snapshot.json"
    snapshot_path.write_text(json.dumps(before, sort_keys=True) + "\n", encoding="utf-8")

    seed_demo_data(migrated_session)
    after = {
        "sevadar": migrated_session.execute(text("SELECT COUNT(*) FROM sevadar")).scalar_one(),
        "sangat": migrated_session.execute(text("SELECT COUNT(*) FROM sangat")).scalar_one(),
        "seva": migrated_session.execute(text("SELECT COUNT(*) FROM seva")).scalar_one(),
    }
    assert after == before
    assert json.loads(snapshot_path.read_text(encoding="utf-8")) == before
    assert "sevadar_availability" not in set(inspect(bind).get_table_names())


def test_drop_migration_revision_present_and_create_archive_labelled():
    create_rev = (
        REPO_ROOT / "apps/backend/app/alembic/versions/0002_sevadar_availability.py"
    ).read_text(encoding="utf-8")
    assert "ARCHIVE EVIDENCE" in create_rev

    drop_rev = (
        REPO_ROOT / "apps/backend/app/alembic/versions/0056_drop_sevadar_availability.py"
    ).read_text(encoding="utf-8")
    assert "0056_drop_sevadar_availability" in drop_rev
    assert "drop_table" in drop_rev
    assert 'down_revision = "0055_login_throttle"' in drop_rev
