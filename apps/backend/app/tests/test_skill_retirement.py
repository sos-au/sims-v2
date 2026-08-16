"""Retirement coverage for the sevadar skill schema and imports."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import event, inspect, text
from sqlmodel import Session, create_engine

from app import fixtures
from app.api.routes.sevadars import SevadarRegister, SevadarUpdate
from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.services.skill_retirement import (
    ARCHIVE_IMPORT_DENY_WRITERS,
    SKILLS_RETIRED_DETAIL,
    assert_archive_import_denied,
    deny_skill_import,
    reject_retired_skill_payload,
)
from app.tests.conftest import _run_migrations

pytestmark = [pytest.mark.unit, pytest.mark.migration]

REPO_ROOT = Path(__file__).resolve().parents[4]
BACKEND_APP = REPO_ROOT / "apps" / "backend" / "app"


def test_skill_tables_are_dropped_after_cleanup_migration(migrated_session: Session):
    tables = set(inspect(migrated_session.get_bind()).get_table_names())
    assert "skill" not in tables
    assert "sevadar_skill" not in tables


def test_cleanup_migration_refuses_existing_skill_rows(tmp_path: Path):
    db_url = f"sqlite:///{tmp_path / 'skill-retirement.db'}"
    _run_migrations(db_url, "0097_induction_certificate_report_permissions")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO skill "
                "(id, code, name, is_active, created_at, updated_at) "
                "VALUES ('retired-skill', 'RET', 'Retired', 1, "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            )
        )
    engine.dispose()

    with pytest.raises(RuntimeError, match="explicit disposal"):
        _run_migrations(db_url)


def test_skill_retirement_rejects_stale_payloads():
    with pytest.raises(ValueError, match=SKILLS_RETIRED_DETAIL):
        reject_retired_skill_payload({"skill_ids": ["legacy-skill"]})


def test_api_models_reject_retired_skill_fields():
    with pytest.raises(ValidationError, match=SKILLS_RETIRED_DETAIL):
        SevadarUpdate.model_validate({"skill_ids": []})
    with pytest.raises(ValidationError, match=SKILLS_RETIRED_DETAIL):
        SevadarRegister.model_validate(
            {"centre_id": "centre-1", "first_name": "Retired", "skill_ids": []}
        )


def test_skill_import_writers_fail_closed():
    assert "scripts/migrate_skills_certs.py" in ARCHIVE_IMPORT_DENY_WRITERS
    with pytest.raises(RuntimeError, match="skill import/write is denied"):
        deny_skill_import(writer="scripts/migrate_skills_certs.py")
    with pytest.raises(RuntimeError, match="skill import/write is denied"):
        assert_archive_import_denied(writer="app.fixtures.seed_reference_data")


def test_reference_fixture_contains_no_skills():
    payload = fixtures._read_fixture(
        fixtures.FIXTURE_ROOT / "reference" / "legacy_configuration.json"
    )
    assert "skills" not in payload
    assert not any(row.get("field_name") == "Skill Type" for row in payload["codes"])


def test_skill_retirement_source_tree_has_no_operational_references():
    allowed = {
        "services/skill_retirement.py",
        "fixtures.py",
        "tests/test_skill_retirement.py",
        "alembic/versions/0003_skills_certs.py",
        "alembic/versions/0029_types_per_centre.py",
        "alembic/versions/0098_retire_skills.py",
    }
    needles = ("Skill", "skill_ids", "skill-catalog", "sevadar_skill")
    offenders: list[str] = []
    for path in BACKEND_APP.rglob("*.py"):
        relative = path.relative_to(BACKEND_APP).as_posix()
        if relative in allowed:
            continue
        source = path.read_text(encoding="utf-8")
        if any(needle in source for needle in needles):
            offenders.append(relative)
    assert offenders == []


def test_cleanup_migration_does_not_leave_skill_rows(migrated_session: Session):
    bind = migrated_session.get_bind()
    assert not inspect(bind).has_table("skill")
    assert not inspect(bind).has_table("sevadar_skill")
    assert migrated_session.execute(text("SELECT 1")).scalar_one() == 1
