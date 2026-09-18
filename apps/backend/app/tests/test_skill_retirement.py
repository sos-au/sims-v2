"""Retirement coverage for the sevadar skill schema and imports."""

from __future__ import annotations

import importlib.util
import os
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy import event, inspect, text
from sqlmodel import Session, create_engine

from app import fixtures
from app.api.routes.sevadars import SevadarRegister, SevadarUpdate
from app.cli import CliError, dispose_retired_skills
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


def _load_root_script(name: str) -> Any:
    path = REPO_ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load script: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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


@pytest.mark.parametrize("db_name", ["sims-dev.db", "sims-e2e.db"])
def test_development_cli_disposes_retired_skill_rows(tmp_path: Path, monkeypatch, db_name: str):
    backend_root = Path.cwd()
    monkeypatch.setenv("APP_ENV", "development")
    db_path = tmp_path / ".local" / db_name
    db_path.parent.mkdir()
    db_url = f"sqlite:///{db_path}"
    _run_migrations(db_url, "0097_induction_certificate_report_permissions")
    engine = create_engine(db_url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO skill "
                    "(id, code, name, is_active, created_at, updated_at) "
                    "VALUES ('retired-skill', 'RET', 'Retired', 1, "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )
    finally:
        engine.dispose()

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DB_URL", db_url)
    assert dispose_retired_skills() == 0
    monkeypatch.chdir(backend_root)
    _run_migrations(db_url)

    engine = create_engine(db_url)
    try:
        with engine.connect() as connection:
            assert not inspect(connection).has_table("skill")
            assert not inspect(connection).has_table("sevadar_skill")
    finally:
        engine.dispose()


def test_development_cli_refuses_retired_skill_disposal_outside_development(
    monkeypatch,
):
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(CliError, match="APP_ENV=development"):
        dispose_retired_skills()


def test_cleanup_migration_downgrade_recreates_empty_archive_tables(tmp_path: Path):
    db_url = f"sqlite:///{tmp_path / 'skill-retirement-downgrade.db'}"
    _run_migrations(db_url)

    previous_db_url = os.environ.get("DB_URL")
    os.environ["DB_URL"] = db_url
    try:
        config = Config("alembic.ini")
        config.set_main_option("sqlalchemy.url", db_url)
        command.downgrade(config, "0097_induction_certificate_report_permissions")
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url

    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        bind = inspect(engine)
        assert bind.has_table("skill")
        assert bind.has_table("sevadar_skill")
        with engine.connect() as connection:
            assert connection.execute(text("SELECT COUNT(*) FROM skill")).scalar_one() == 0
            assert connection.execute(text("SELECT COUNT(*) FROM sevadar_skill")).scalar_one() == 0
    finally:
        engine.dispose()

    _run_migrations(db_url)
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    try:
        assert not inspect(engine).has_table("skill")
        assert not inspect(engine).has_table("sevadar_skill")
    finally:
        engine.dispose()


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
    assert not any(
        "skill" in table.casefold() for table in payload["provenance"]["excluded_tables"]
    )


def test_legacy_configuration_import_filters_retired_skill_codes():
    importer = _load_root_script("import_legacy_configuration")
    assert importer._is_retired_code({"field_name": "Skill Type"})
    assert importer._is_retired_code({"field_name": "skill_type"})
    assert not importer._is_retired_code({"field_name": "Centre Type"})

    assert fixtures._is_retired_skill_code({"field_name": "Skill Type"})
    assert fixtures._is_retired_skill_code({"field_name": "skill_type"})


def test_legacy_configuration_import_filters_removed_demo_values():
    importer = _load_root_script("import_legacy_configuration")

    assert importer._is_removed_demo_certificate({"id": 5, "name": "COVID-19 Digital Certificate"})
    assert importer._is_removed_demo_certificate({"id": 6, "name": "Third Booster"})
    assert importer._is_removed_demo_certificate(
        {"id": 99, "name": "COVID-19 infection control training"}
    )
    assert not importer._is_removed_demo_certificate({"id": 5, "name": "First Aid Certificate"})
    assert not importer._is_removed_demo_certificate({"id": 6, "name": "Automotive Certificate"})

    assert importer._is_removed_demo_code({"field_name": "COVID Vax Status"})
    assert importer._is_removed_demo_code(
        {"field_name": "Centre Type", "long_description": "COVID vaccination"}
    )
    assert not importer._is_removed_demo_code({"field_name": "Centre Type"})


def test_qa_fixture_rejects_retired_skill_tables(tmp_path: Path):
    database = tmp_path / "stale-qa.db"
    connection = sqlite3.connect(database)
    try:
        connection.execute("CREATE TABLE skill (id TEXT)")
    finally:
        connection.close()

    builder = _load_root_script("build_qa_fixture")
    with pytest.raises(RuntimeError, match="retired table skill"):
        builder.prepare_database(database, {})


def test_qa_fixture_rejects_removed_demo_certificate(tmp_path: Path):
    database = tmp_path / "removed-certificate-qa.db"
    connection = sqlite3.connect(database)
    try:
        connection.execute("CREATE TABLE certificate_type (name TEXT)")
        connection.execute(
            "INSERT INTO certificate_type (name) VALUES (?)",
            ("COVID-19 Digital Certificate",),
        )
        connection.commit()
    finally:
        connection.close()

    builder = _load_root_script("build_qa_fixture")
    with pytest.raises(RuntimeError, match="removed certificate"):
        builder.prepare_database(database, {})


def test_skill_retirement_source_tree_has_no_operational_references():
    historical_files = {
        "apps/backend/app/alembic/versions/0003_skills_certs.py",
        "apps/backend/app/alembic/versions/0004_families.py",
        "apps/backend/app/alembic/versions/0029_types_per_centre.py",
        "apps/backend/app/alembic/versions/0098_retire_skills.py",
        "apps/backend/app/alembic/versions/0099_family_phone_tree.py",
        "apps/backend/app/alembic/versions/0115_domain_contracts.py",
    }
    test_files = {
        "apps/backend/app/tests/test_availability_retirement.py",
        "apps/backend/app/tests/test_skill_retirement.py",
    }
    allowed_fragments = {
        "apps/backend/app/api/routes/sevadars.py": (
            "from app.services.skill_retirement import reject_retired_skill_payload",
            "data = reject_retired_skill_payload(data)",
        ),
        "apps/backend/app/fixtures.py": (
            "def _is_retired_skill_code(row: dict[str, Any]) -> bool:",
            'return field_name in {"skill", "skill type"}',
            'if "skills" in payload or any(_is_retired_skill_code(row) for row in '
            'payload.get("codes", [])):',
            'raise ValueError("legacy skill configuration is retired")',
        ),
        "apps/backend/app/cli.py": (
            'RETIRED_SKILL_TABLES = ("sevadar_skill", "skill")',
            "def dispose_retired_skills() -> int:",
            '"""Remove retired skill rows from approved local development SQLite only."""',
            'raise CliError("retired skill disposal requires APP_ENV=development")',
            'raise CliError("retired skill disposal requires an approved local SQLite database")',
            "for table_name in RETIRED_SKILL_TABLES:",
            'details = ", ".join(f"{table}={counts[table]}" for table in RETIRED_SKILL_TABLES)',
            'print(f"PASS: disposed retired skill rows: {details}")',
            'db_subparsers.add_parser("dispose-retired-skills")',
            'if args.command == "db" and args.db_command == "dispose-retired-skills":',
            "return dispose_retired_skills()",
        ),
        "apps/backend/app/services/skill_retirement.py": (
            '"""Retirement guard for sevadar skills.',
            "Skills are no longer part of SIMS operational data. Historical migration",
            "evidence may mention them, but no runtime writer may recreate skill rows.",
            'SKILLS_RETIRED_DETAIL = "Sevadar skills are retired and are not supported by SIMS."',
            '"scripts/migrate_skills_certs.py",',
            '"POST/PATCH /api/v1/sevadars (skill_ids field)",',
            "def reject_retired_skill_payload(data: Any) -> Any:",
            '"""Fail closed when a request body still carries retired skill fields."""',
            'if isinstance(data, dict) and {"skill_ids", "skills"}.intersection(data):',
            "raise ValueError(SKILLS_RETIRED_DETAIL)",
            "def deny_skill_import(*, writer: str) -> None:",
            '"""Refuse legacy, fixture or script writers that would recreate skill rows."""',
            'f"{writer}: sevadar skill import/write is denied "',
            '"(retired schema; no skill data is migrated)."',
            "deny_skill_import(writer=writer)",
        ),
        "apps/backend/scripts/migrate_certificates.py": (
            "Legacy skills are intentionally excluded. Skills are retired and must not be",
        ),
        "apps/backend/scripts/migrate_skills_certs.py": (
            '"""Retired legacy skill migration entrypoint.',
            "Skills are retired. Use ``migrate_certificates.py`` for the supported",
            "from app.services.skill_retirement import deny_skill_import",
            'deny_skill_import(writer="scripts/migrate_skills_certs.py")',
        ),
        "scripts/build_qa_fixture.py": ('RETIRED_TABLES = ("skill", "sevadar_skill")',),
        "scripts/import_legacy_configuration.py": (
            '"sevamgmt_sevadar_skills",',
            '"sevamgmt_skill",',
            'RETIRED_CODE_FIELDS = frozenset({"skill", "skill type", "skill_type"})',
            "PROVENANCE_EXCLUDED_TABLES = frozenset(",
            'table for table in FORBIDDEN_TABLES if "skill" not in table.casefold()',
        ),
    }
    needles = ("skill", "skill_ids", "skill-catalog", "sevadar_skill")
    offenders: list[str] = []
    roots = (
        REPO_ROOT / "apps/backend/app",
        REPO_ROOT / "apps/backend/fixtures",
        REPO_ROOT / "apps/backend/scripts",
        REPO_ROOT / "apps/frontend/src",
        REPO_ROOT / "scripts",
    )
    for root in roots:
        for path in root.rglob("*"):
            if path.suffix not in {".py", ".sql", ".ts", ".tsx", ".json", ".yaml", ".yml"}:
                continue
            relative = path.relative_to(REPO_ROOT).as_posix()
            source = path.read_text(encoding="utf-8").casefold()
            if (
                relative in historical_files
                or relative in test_files
                or relative.startswith("apps/backend/app/legacy_migration/")
            ):
                # Migration mappings preserve retired source taxonomy by design.
                continue
            for fragment in allowed_fragments.get(relative, ()):
                source = source.replace(fragment.casefold(), "")
            if any(needle in source for needle in needles):
                offenders.append(relative)
    assert offenders == []


def test_cleanup_migration_does_not_leave_skill_rows(migrated_session: Session):
    bind = migrated_session.get_bind()
    assert not inspect(bind).has_table("skill")
    assert not inspect(bind).has_table("sevadar_skill")
    assert migrated_session.execute(text("SELECT 1")).scalar_one() == 1
