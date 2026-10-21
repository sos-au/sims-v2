"""Tests for the Plan 18 backend test harness."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.util.exc import CommandError
from sqlalchemy import event, text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, create_engine

from app.cli import CliError, assert_disposable_sqlite, assert_test_database, main
from app.core.config import settings
from app.core.sqlite import configure_sqlite_connection, engine_connect_args, sqlite_journal_mode
from app.tests.conftest import TEST_MEDIA_ROOT, _run_migrations, pytest_sessionfinish

CURRENT_MIGRATION_HEAD = ScriptDirectory.from_config(Config("alembic.ini")).get_heads()[0]


@pytest.mark.runtime
def test_test_media_root_is_separate_from_runtime_uploads():
    assert Path(settings.STORAGE_LOCAL_ROOT) == TEST_MEDIA_ROOT


@pytest.mark.integration
def test_migrated_session_has_alembic_version(migrated_session):
    version = migrated_session.exec(text("select version_num from alembic_version")).one()
    assert version


@pytest.mark.integration
def test_migrated_sqlite_enables_foreign_keys(migrated_session):
    enabled = migrated_session.exec(text("pragma foreign_keys")).one()
    assert enabled[0] == 1


@pytest.mark.integration
def test_migrated_sqlite_uses_local_runtime_pragmas(migrated_session):
    expected = {
        "busy_timeout": 10000,
        "synchronous": 2,
        "temp_store": 2,
        "cache_size": -32000,
    }

    for pragma, value in expected.items():
        row = migrated_session.exec(text(f"pragma {pragma}")).one()
        assert row[0] == value


@pytest.mark.runtime
def test_old_sqlite_uses_rollback_journal(monkeypatch):
    monkeypatch.setattr("app.core.sqlite.sqlite3.sqlite_version_info", (3, 50, 4))

    assert sqlite_journal_mode() == "DELETE"


@pytest.mark.runtime
def test_old_sqlite_connection_uses_rollback_pragmas(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("app.core.sqlite.sqlite3.sqlite_version_info", (3, 50, 4))
    db_url = f"sqlite:///{tmp_path / 'rollback.db'}"
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with engine.connect() as connection:
            assert connection.exec_driver_sql("PRAGMA journal_mode").scalar_one() == "delete"
            assert connection.exec_driver_sql("PRAGMA synchronous").scalar_one() == 2
    finally:
        engine.dispose()


@pytest.mark.runtime
@pytest.mark.parametrize(
    ("db_name", "message"),
    [
        ("db.sqlite3", "unsafe database name"),
        ("legacy_db.sqlite3", "unsafe database name"),
        ("sims.db", "unsafe database name"),
        ("sims-dev.db", "development database"),
        ("production.db", "not approved"),
    ],
)
def test_test_database_guard_rejects_unsafe_database_names(db_name: str, message: str):
    with pytest.raises(CliError, match=message):
        assert_test_database(f"sqlite:///./{db_name}")


@pytest.mark.runtime
def test_test_database_guard_accepts_approved_paths(tmp_path: Path):
    project_path = (Path.cwd() / ".local/test-sims.db").resolve()
    temp_path = tmp_path / "temporary.db"

    assert assert_test_database("sqlite:///./.local/test-sims.db") == project_path
    assert assert_test_database(f"sqlite:///{temp_path}") == temp_path


@pytest.mark.runtime
def test_test_database_guard_accepts_runner_temp_path(tmp_path: Path, monkeypatch):
    runner_temp = tmp_path / "runner-temp"
    runner_temp.mkdir()
    database_path = runner_temp / "sims-qa.db"
    monkeypatch.setenv("RUNNER_TEMP", str(runner_temp))

    assert assert_test_database(f"sqlite:///{database_path}") == database_path


@pytest.mark.integration
def test_existing_paper_print_revision_reaches_current_head(tmp_path: Path):
    db_url = f"sqlite:///{tmp_path / 'paper-print-upgrade.db'}"
    _run_migrations(db_url, "0067_id_card_paper_print")
    now = datetime(2026, 1, 1)
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO centre (id, name, code, is_active, created_at, updated_at) "
                "VALUES ('centre-card', 'Card Centre', 'CARD', 1, :now, :now)"
            ),
            {"now": now},
        )
        connection.execute(
            text(
                "INSERT INTO sangat "
                "(id, centre_id, first_name, last_name, gender, status, "
                "contact_preference, created_at, updated_at) "
                "VALUES ('sangat-card', 'centre-card', 'Card', 'Holder', 'FEMALE', "
                "'ACTIVE', 'UNSPECIFIED', :now, :now)"
            ),
            {"now": now},
        )
        connection.execute(
            text(
                "INSERT INTO sevadar "
                "(id, sangat_id, status, induction_completed, verified, created_at, updated_at) "
                "VALUES ('sevadar-card', 'sangat-card', 'ACTIVE', 0, 0, :now, :now)"
            ),
            {"now": now},
        )
        connection.execute(
            text(
                "INSERT INTO id_card "
                "(id, centre_id, sevadar_id, card_code, status, issued_at, active_key, "
                "created_at, updated_at) "
                "VALUES ('card-1', 'centre-card', 'sevadar-card', 'IDC-1', 'DRAFT', :now, "
                "'sevadar-card', :now, :now)"
            ),
            {"now": now},
        )
        connection.execute(
            text(
                "INSERT INTO id_card "
                "(id, centre_id, sevadar_id, card_code, status, issued_at, expires_at, "
                "created_at, updated_at) "
                "VALUES ('card-2', 'centre-card', 'sevadar-card', 'IDC-2', 'EXPIRED', :now, "
                ":now, :now, :now)"
            ),
            {"now": now},
        )
        connection.execute(
            text(
                "INSERT INTO id_card_batch "
                "(id, centre_id, batch_number, status, output_format, item_count, warning_count, "
                "created_at, updated_at) "
                "VALUES ('batch-1', 'centre-card', 'CARD-ID-20260101-001', 'OUTPUT_GENERATED', "
                "'PAPER_PDF', 1, 0, :now, :now)"
            ),
            {"now": now},
        )
        connection.execute(
            text(
                "INSERT INTO id_card_batch "
                "(id, centre_id, batch_number, status, output_format, item_count, warning_count, "
                "created_at, updated_at) "
                "VALUES ('batch-2', 'centre-card', 'CARD-ID-20260101-001', 'OUTPUT_GENERATED', "
                "'PAPER_PDF', 0, 0, :now, :now)"
            ),
            {"now": now},
        )
        connection.execute(
            text(
                "INSERT INTO id_card_event "
                "(id, id_card_id, centre_id, batch_id, event_type, source, occurred_at, "
                "created_at, updated_at) "
                "VALUES ('event-1', 'card-1', 'centre-card', 'batch-1', 'ISSUED', 'API', "
                ":now, :now, :now)"
            ),
            {"now": now},
        )
        connection.execute(
            text(
                "INSERT INTO id_card_batch_item "
                "(id, batch_id, card_id, sevadar_id, print_order, validation_state, "
                "created_at, updated_at) "
                "VALUES ('item-1', 'batch-1', 'card-1', 'sevadar-card', 1, 'OK', :now, :now)"
            ),
            {"now": now},
        )
    engine.dispose()
    _run_migrations(db_url)

    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with Session(engine) as session:
        version = session.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        assert version == CURRENT_MIGRATION_HEAD
        tables = {
            row[0]
            for row in session.execute(
                text("SELECT name FROM sqlite_master WHERE type = 'table'")
            ).all()
        }
        assert {"id_card_batch", "id_card_template", "audit_log"} <= tables
        id_card_columns = {
            row[1] for row in session.execute(text("PRAGMA table_info(id_card)")).all()
        }
        assert "expires_at" not in id_card_columns
        assert session.execute(
            text("SELECT status FROM id_card WHERE id = 'card-2'")
        ).scalar_one() == ("REVOKED")
        template = session.execute(
            text(
                "SELECT template_key, version, sos_label, return_address_label, "
                "badgy_barcode_template, badgy_local_root, card_id_column "
                "FROM id_card_template WHERE centre_id = 'centre-card'"
            )
        ).one()
        assert template == (
            "PERMANENT",
            "v1",
            "SOS",
            "If lost/found, please return to:",
            "{token}",
            r"C:\SIMS-CardPrint",
            "Text5",
        )
        batch_numbers = (
            session.execute(text("SELECT batch_number FROM id_card_batch ORDER BY id"))
            .scalars()
            .all()
        )
        assert len(batch_numbers) == len(set(batch_numbers))
        foreign_keys = session.execute(text("PRAGMA foreign_key_list(id_card_event)")).all()
        assert any(row[2] == "id_card_batch" for row in foreign_keys)
        triggers = {
            row[0]
            for row in session.execute(
                text("SELECT name FROM sqlite_master WHERE type = 'trigger'")
            ).all()
        }
        assert "trg_id_card_event_no_update" in triggers
    engine.dispose()


@pytest.mark.runtime
def test_verify_test_database_rejects_development_database(monkeypatch, capsys):
    monkeypatch.setenv("DB_URL", "sqlite:///./sims-dev.db")

    assert main(["verify-test-database"]) == 1
    assert "refusing development database" in capsys.readouterr().out


@pytest.mark.runtime
@pytest.mark.parametrize(
    "db_url",
    ["sqlite://", "sqlite:///:memory:", "mysql+pymysql://user:pass@localhost/sims"],
)
def test_disposable_guard_requires_file_backed_sqlite(db_url: str):
    with pytest.raises(CliError, match="file-backed SQLite"):
        assert_disposable_sqlite(db_url)


@pytest.mark.runtime
def test_disposable_guard_rejects_directory_path(tmp_path: Path):
    database_dir = tmp_path / "database"
    database_dir.mkdir()

    with pytest.raises(CliError, match="database path is a directory"):
        assert_disposable_sqlite(f"sqlite:///{database_dir}")


@pytest.mark.runtime
@pytest.mark.parametrize("previous_db_url", [None, "sqlite:///./previous.db"])
def test_missing_migration_revision_fails_closed(
    tmp_path: Path, monkeypatch, previous_db_url: str | None
):
    db_url = f"sqlite:///{tmp_path / 'missing-revision.db'}"
    if previous_db_url is None:
        monkeypatch.delenv("DB_URL", raising=False)
    else:
        monkeypatch.setenv("DB_URL", previous_db_url)

    with pytest.raises(CommandError, match="Can't locate revision"):
        _run_migrations(db_url, "missing-revision")

    if previous_db_url is None:
        assert "DB_URL" not in os.environ
    else:
        assert os.environ["DB_URL"] == previous_db_url


@pytest.mark.runtime
def test_database_configuration_reads_environment_before_import(tmp_path: Path):
    database_path = tmp_path / "pre-import.db"
    environment = os.environ.copy()
    environment["DB_URL"] = f"sqlite:///{database_path}"
    environment["APP_ENV"] = "test"

    result = subprocess.run(
        [sys.executable, "-c", "from app.core.database import engine; print(engine.url.database)"],
        cwd=Path(__file__).resolve().parents[2],
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == str(database_path)


@pytest.mark.runtime
def test_env_test_loads_before_database_import():
    backend_root = Path(__file__).resolve().parents[2]
    uv_path = os.environ.get("UV") or shutil.which("uv")
    assert uv_path is not None, "uv executable required for .env.test loading probe"
    result = subprocess.run(
        [
            uv_path,
            "run",
            "--locked",
            "--env-file",
            ".env.test",
            "python",
            "-c",
            "import os; from app.core.database import engine; "
            "print(os.environ['DB_URL']); print(engine.url.database)",
        ],
        cwd=backend_root,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "sqlite:///./.local/test-sims.db",
        "./.local/test-sims.db",
    ]


@pytest.mark.integration
def test_migrated_fixture_removes_database_sidecars(tmp_path: Path):
    backend_root = Path(__file__).resolve().parents[2]
    probe = tmp_path / "test_migrated_fixture_cleanup.py"
    probe.write_text(
        """
import pytest
from pathlib import Path

pytestmark = pytest.mark.integration


def test_probe(migrated_engine):
    database_path = Path(migrated_engine.url.database)
    for suffix in ("", "-wal", "-shm", "-journal"):
        Path(f"{database_path}{suffix}").touch()
    assert False
"""
    )
    base_temp = tmp_path / "pytest-tmp"

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-c",
            str(backend_root / "pyproject.toml"),
            "-p",
            "app.tests.conftest",
            "--rootdir",
            str(backend_root),
            "--basetemp",
            str(base_temp),
            str(probe),
        ],
        cwd=Path(__file__).resolve().parents[2],
        capture_output=True,
        text=True,
        check=False,
        timeout=180,
    )

    assert result.returncode == 1, result.stdout + result.stderr
    assert not list(base_temp.rglob("sims-integration.db*"))


@pytest.mark.integration
def test_migrated_fixture_migrates_once_and_isolates_each_test(tmp_path: Path):
    backend_root = Path(__file__).resolve().parents[2]
    probe = tmp_path / "test_migrated_fixture_template.py"
    probe.write_text(
        """
import pytest
from sqlalchemy import text

import app.tests.conftest as harness

pytestmark = pytest.mark.integration
calls = []
_original = harness._run_migrations


def _counting(db_url, revision="head"):
    calls.append(db_url)
    _original(db_url, revision)


harness._run_migrations = _counting


def test_first(migrated_engine):
    with migrated_engine.begin() as connection:
        connection.execute(text("create table probe_marker (id integer)"))


def test_second(migrated_engine):
    with migrated_engine.connect() as connection:
        marker = connection.execute(
            text("select name from sqlite_master where name = 'probe_marker'")
        ).all()
        version = connection.execute(text("select version_num from alembic_version")).all()
    assert marker == []
    assert len(version) == 1
    assert len(calls) == 1
"""
    )

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-c",
            str(backend_root / "pyproject.toml"),
            "-p",
            "app.tests.conftest",
            "--rootdir",
            str(backend_root),
            "--basetemp",
            str(tmp_path / "pytest-tmp"),
            str(probe),
        ],
        cwd=backend_root,
        capture_output=True,
        text=True,
        check=False,
        timeout=180,
    )

    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.runtime
def test_pytest_runs_xfail_tests_instead_of_accepting_them(tmp_path: Path):
    backend_root = Path(__file__).resolve().parents[2]
    probe = tmp_path / "test_forced_xfail.py"
    probe.write_text(
        """
import pytest

pytestmark = pytest.mark.unit


@pytest.mark.xfail
def test_forced_failure():
    assert False
"""
    )

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-c",
            str(backend_root / "pyproject.toml"),
            "-p",
            "app.tests.conftest",
            "--rootdir",
            str(backend_root),
            str(probe),
        ],
        cwd=Path(__file__).resolve().parents[2],
        capture_output=True,
        text=True,
        check=False,
        timeout=180,
    )

    assert result.returncode == 1, result.stdout + result.stderr


@pytest.mark.runtime
def test_skip_hook_fails_session_when_skips_are_forbidden(monkeypatch):
    class Reporter:
        stats = {"skipped": [object()]}

    session = SimpleNamespace(
        config=SimpleNamespace(pluginmanager=SimpleNamespace(getplugin=lambda _: Reporter()))
    )
    session.exitstatus = pytest.ExitCode.OK
    monkeypatch.setenv("PYTEST_FAIL_ON_SKIP", "1")

    pytest_sessionfinish(session, pytest.ExitCode.OK)

    assert session.exitstatus == pytest.ExitCode.TESTS_FAILED


@pytest.mark.runtime
def test_skip_hook_preserves_success_without_skips(monkeypatch):
    class Reporter:
        stats = {}

    session = SimpleNamespace(
        config=SimpleNamespace(pluginmanager=SimpleNamespace(getplugin=lambda _: Reporter()))
    )
    session.exitstatus = pytest.ExitCode.OK
    monkeypatch.setenv("PYTEST_FAIL_ON_SKIP", "1")

    pytest_sessionfinish(session, pytest.ExitCode.OK)

    assert session.exitstatus == pytest.ExitCode.OK


@pytest.mark.runtime
def test_pytest_skip_is_nonzero_when_skips_are_forbidden(tmp_path: Path):
    backend_root = Path(__file__).resolve().parents[2]
    probe = tmp_path / "test_unexpected_skip.py"
    probe.write_text(
        """
import pytest

pytestmark = pytest.mark.unit


def test_unexpected_skip():
    pytest.skip("probe")
"""
    )
    environment = os.environ.copy()
    environment["PYTEST_FAIL_ON_SKIP"] = "1"

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-c",
            str(backend_root / "pyproject.toml"),
            "-p",
            "app.tests.conftest",
            "--rootdir",
            str(backend_root),
            str(probe),
        ],
        cwd=Path(__file__).resolve().parents[2],
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=180,
    )

    assert result.returncode == 1, result.stdout + result.stderr


@pytest.mark.integration
def test_identifier_migration_preserves_populated_centre_references(tmp_path: Path):
    db_url = f"sqlite:///{tmp_path / 'identifier-migration.db'}"
    _run_migrations(db_url, "0033_username_login_identity")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    now = datetime(2026, 1, 1)
    with Session(engine) as session:
        session.execute(
            text(
                "INSERT INTO centre "
                "(id, name, code, is_active, created_at, updated_at) "
                "VALUES (:id, :name, :code, 1, :now, :now)"
            ),
            {"id": "centre-1", "name": "Melbourne", "code": "mel", "now": now},
        )
        session.execute(
            text(
                "INSERT INTO centre "
                "(id, name, code, is_active, created_at, updated_at) "
                "VALUES ('centre-2', 'Launceston', 'LST', 1, :now, :now)"
            ),
            {"now": now},
        )
        session.execute(
            text(
                "INSERT INTO centre "
                "(id, name, code, is_active, created_at, updated_at) "
                "VALUES ('centre-3', 'Hobart', 'HBA', 1, :now, :now)"
            ),
            {"now": now},
        )
        session.execute(
            text(
                "INSERT INTO member "
                "(id, centre_id, first_name, last_name, gender, status, "
                "contact_preference, created_at, updated_at) "
                "VALUES (:id, :centre_id, 'Asha', 'Kaur', 'FEMALE', 'ACTIVE', "
                "'UNSPECIFIED', :now, :now)"
            ),
            {"id": "member-1", "centre_id": "centre-1", "now": now},
        )
        session.execute(
            text(
                "INSERT INTO file "
                "(id, entity_type, entity_id, document_type, storage_key, content_type, "
                "size_bytes, created_at, updated_at) "
                "VALUES (:id, 'member', 'member-1', 'profile_photo', 'member/master.jpg', "
                "'image/jpeg', 1, :now, :now)"
            ),
            {"id": "file-1", "now": now},
        )
        session.execute(text("UPDATE member SET photo_file_id = 'file-1' WHERE id = 'member-1'"))
        session.commit()
    engine.dispose()

    _run_migrations(db_url)

    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with Session(engine) as session:
        assert (
            session.execute(text("SELECT code FROM centre WHERE id = 'centre-1'")).scalar_one()
            == "MEL"
        )
        assert (
            session.execute(text("SELECT centre_id FROM sangat WHERE id = 'member-1'")).scalar_one()
            == "centre-1"
        )
        assert (
            session.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == CURRENT_MIGRATION_HEAD
        )
    engine.dispose()


@pytest.mark.integration
def test_site_scope_migration_recovers_partial_sqlite_state(tmp_path: Path):
    db_url = f"sqlite:///{tmp_path / 'partial-site-scope.db'}"
    _run_migrations(db_url, "0035_attendance_day_index")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO centre "
                "(id, name, code, is_active, created_at, updated_at) "
                "VALUES ('centre-1', 'Melbourne', 'MEL', 1, :now, :now)"
            ),
            {"now": datetime(2026, 1, 1)},
        )
        connection.execute(
            text("ALTER TABLE centre ADD COLUMN centre_type VARCHAR(9) DEFAULT 'PARENT' NOT NULL")
        )
        connection.execute(text("ALTER TABLE centre ADD COLUMN parent_centre_id VARCHAR(36)"))
        connection.execute(
            text(
                "ALTER TABLE centre ADD COLUMN timezone VARCHAR(64) "
                "DEFAULT 'Australia/Melbourne' NOT NULL"
            )
        )
        connection.execute(
            text("UPDATE centre SET timezone = 'Pacific/Auckland' WHERE id = 'centre-1'")
        )
        connection.execute(
            text(
                "INSERT INTO centre "
                "(id, name, code, state, is_active, centre_type, timezone, created_at, updated_at) "
                "VALUES ('centre-2', 'Sydney', 'SYD', 'NSW', 1, 'PARENT', "
                "'Australia/Melbourne', :now, :now)"
            ),
            {"now": datetime(2026, 1, 1)},
        )
        connection.execute(
            text(
                "INSERT INTO centre "
                "(id, name, code, state, is_active, centre_type, timezone, created_at, updated_at) "
                "VALUES ('centre-3', 'Launceston', 'LST', 'TAS', 1, 'PARENT', "
                "'Australia/Melbourne', :now, :now)"
            ),
            {"now": datetime(2026, 1, 1)},
        )
        connection.execute(
            text(
                "INSERT INTO centre "
                "(id, name, code, state, is_active, centre_type, timezone, created_at, updated_at) "
                "VALUES ('centre-4', 'Hobart', 'HBA', 'TAS', 1, 'PARENT', "
                "'Australia/Melbourne', :now, :now)"
            ),
            {"now": datetime(2026, 1, 1)},
        )
        connection.execute(text("ALTER TABLE user_centre_role ADD COLUMN valid_from DATETIME"))
        connection.execute(text("ALTER TABLE user_centre_role ADD COLUMN revoked_at DATETIME"))
        connection.execute(text("ALTER TABLE user_centre_role ADD COLUMN revoked_by VARCHAR(36)"))
        connection.execute(text("ALTER TABLE user_centre_role ADD COLUMN grant_source VARCHAR(32)"))
    engine.dispose()

    _run_migrations(db_url)

    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with Session(engine) as session:
        version = session.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        assert version == CURRENT_MIGRATION_HEAD
        assert (
            session.execute(text("SELECT timezone FROM centre WHERE id = 'centre-1'")).scalar_one()
            == "Pacific/Auckland"
        )
        assert (
            session.execute(text("SELECT timezone FROM centre WHERE id = 'centre-2'")).scalar_one()
            == "Australia/Sydney"
        )
        role_columns = {
            row[1] for row in session.execute(text("PRAGMA table_info(user_centre_role)")).all()
        }
        assert {"valid_from", "revoked_at", "revoked_by", "grant_source"} <= role_columns
        with pytest.raises(IntegrityError):
            session.execute(
                text(
                    "INSERT INTO centre "
                    "(id, name, code, is_active, centre_type, parent_centre_id, timezone, "
                    "created_at, updated_at) VALUES "
                    "('centre-3', 'Satellite', 'SAT', 1, 'SATELLITE', 'missing', "
                    "'Australia/Melbourne', :now, :now)"
                ),
                {"now": datetime(2026, 1, 1)},
            )
    engine.dispose()
