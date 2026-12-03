"""Shared pytest fixtures.

Unit tests run against an in-memory SQLite database created from SQLModel metadata.
Integration tests use a migrated disposable SQLite file.
"""

from __future__ import annotations

import logging
import os
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

os.environ.setdefault("APP_ENV", "development")

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import event, inspect, text
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

# Import the full model package so every table is registered on the metadata
# before create_all runs (and FK targets exist).
import app.models  # noqa: F401  (side-effect: metadata registration)
from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.models.base import new_uuid
from app.models.centre import Centre
from app.models.database_centre import DatabaseCentre
from app.models.suburb import Suburb
from app.models.user import UserCentreRole
from app.services.auth import seed_rbac

BOUNDARY_MARKERS = {"unit", "integration", "contract", "browser", "runtime"}
TEST_MEDIA_ROOT = Path(__file__).resolve().parents[4] / "tmp" / "test-media"


def insert_historical_centre(
    session: Session,
    *,
    name: str,
    code: str,
    state: str | None = "VIC",
) -> Centre:
    """Insert a centre using only columns present at target migration revision."""
    available = {column["name"] for column in inspect(session.connection()).get_columns("centre")}
    centre_id = new_uuid()
    values: dict[str, Any] = {
        "id": centre_id,
        "name": name,
        "code": code,
        "state": state,
        "street_address": None,
        "suburb": None,
        "postcode": None,
        "is_active": True,
        "notes": None,
        "created_by": None,
        "created_at": "CURRENT_TIMESTAMP",
        "updated_by": None,
        "updated_at": "CURRENT_TIMESTAMP",
        "centre_type": "PARENT",
        "parent_centre_id": None,
        "timezone": "Australia/Melbourne",
        "topology_version": 1,
    }
    columns = [column for column in values if column in available]
    parameters = {
        column: values[column] for column in columns if values[column] != "CURRENT_TIMESTAMP"
    }
    expressions = [
        "CURRENT_TIMESTAMP" if values[column] == "CURRENT_TIMESTAMP" else f":{column}"
        for column in columns
    ]
    session.execute(
        text(f"INSERT INTO centre ({', '.join(columns)}) VALUES ({', '.join(expressions)})"),
        parameters,
    )
    session.flush()
    return Centre.model_construct(
        id=centre_id,
        name=name,
        code=code,
        state=state,
        centre_type="PARENT",
        timezone="Australia/Melbourne",
        is_active=True,
        topology_version=1,
    )


def pytest_collection_modifyitems(items):
    for item in items:
        markers = {marker.name for marker in item.iter_markers()}
        boundaries = markers & BOUNDARY_MARKERS
        if not boundaries:
            raise pytest.UsageError(f"{item.nodeid} has no Plan 18 boundary marker")
        if len(boundaries) > 1:
            raise pytest.UsageError(
                f"{item.nodeid} has multiple Plan 18 boundary markers: {sorted(boundaries)}"
            )


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Make skipped tests visible failures in CI, not silent evidence gaps."""
    if os.environ.get("PYTEST_FAIL_ON_SKIP") != "1":
        return
    terminal_reporter = session.config.pluginmanager.getplugin("terminalreporter")
    skipped = terminal_reporter.stats.get("skipped", []) if terminal_reporter else []
    if skipped:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


@pytest.fixture(autouse=True)
def use_project_test_media(monkeypatch: pytest.MonkeyPatch):
    """Keep test uploads out of runtime storage regardless of test working directory."""
    from app.core.config import settings
    from app.storage import get_storage

    monkeypatch.setattr(settings, "STORAGE_LOCAL_ROOT", str(TEST_MEDIA_ROOT))
    get_storage.cache_clear()
    try:
        yield
    finally:
        get_storage.cache_clear()


@pytest.fixture
def root_logging() -> Iterator[logging.Logger]:
    """Give back the root handlers and the levels that configure_logging sets."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    font_logger = logging.getLogger("fontTools")
    font_level = font_logger.level
    try:
        yield root
    finally:
        for handler in root.handlers:
            if handler not in handlers:
                handler.close()
        root.handlers[:] = handlers
        root.setLevel(level)
        font_logger.setLevel(font_level)


@pytest.fixture(scope="session")
def _tour_eoi_lock_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("tour-eoi-lock")


@pytest.fixture(autouse=True)
def isolate_tour_eoi_sync_lock(monkeypatch: pytest.MonkeyPatch, _tour_eoi_lock_dir: Path):
    """Keep the cross-process tour EOI run lock in this run's temp dir: never
    beside a real database or in a temp dir another test run may share."""
    from app.services import tour_eoi_sync

    monkeypatch.setattr(
        tour_eoi_sync, "lock_path", lambda: _tour_eoi_lock_dir / tour_eoi_sync.LOCK_FILE_NAME
    )


def _reject_integration_marker(request: pytest.FixtureRequest, fixture_name: str) -> None:
    if request.node.get_closest_marker("integration"):
        raise pytest.UsageError(
            f"{request.node.nodeid} is marked integration and must use migrated_{fixture_name}"
        )


@pytest.fixture
def engine(request: pytest.FixtureRequest):
    _reject_integration_marker(request, "engine")
    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(eng)
    try:
        yield eng
    finally:
        eng.dispose()


@pytest.fixture
def session(request: pytest.FixtureRequest, engine):
    _reject_integration_marker(request, "session")
    with Session(engine) as s:
        seed_rbac(s.connection())
        s.commit()
        s.add_all(
            [
                Suburb(name="Brunswick", state="VIC", postcode="3056"),
                Suburb(name="Carlton", state="VIC", postcode="3053"),
                Suburb(name="Elsewhere", state="NSW", postcode="2000"),
                Suburb(name="Elsewhere", state="VIC", postcode="3000"),
                Suburb(name="Footscray", state="VIC", postcode="3011"),
                Suburb(name="Hobart", state="TAS", postcode="7000"),
                Suburb(name="Newtown", state="VIC", postcode="3220"),
                Suburb(name="Only", state="VIC", postcode="3000"),
                Suburb(name="Preston", state="VIC", postcode="3072"),
                Suburb(name="Reservoir", state="VIC", postcode="3073"),
            ]
        )
        s.commit()
        yield s


@pytest.fixture
def configure_database_centre():
    def _configure(session: Session, centre_id: str) -> DatabaseCentre:
        existing = session.exec(select(DatabaseCentre)).first()
        if existing is not None:
            if existing.centre_id != centre_id:
                raise AssertionError("test database centre is already configured")
            return existing
        setting = DatabaseCentre(centre_id=centre_id)
        session.add(setting)
        session.commit()
        return setting

    return _configure


def _sqlite_url(path: Path) -> str:
    return f"sqlite:///{path}"


def _run_migrations(db_url: str, revision: str = "head") -> None:
    previous_db_url = os.environ.get("DB_URL")
    os.environ["DB_URL"] = db_url
    try:
        config = Config("alembic.ini")
        config.set_main_option("sqlalchemy.url", db_url)
        command.upgrade(config, revision)
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url


@pytest.fixture(scope="session")
def migrated_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    # Running every migration per test dominated suite time. Migrate once from
    # empty per session (per worker under xdist) and hand each test its own copy.
    template = tmp_path_factory.mktemp("migrated-template") / "template.db"
    _run_migrations(_sqlite_url(template))
    return template


@pytest.fixture
def migrated_engine(tmp_path: Path, migrated_template: Path):
    db_path = tmp_path / "sims-integration.db"
    db_url = _sqlite_url(db_path)
    # The backup API copies committed pages even while the template is in WAL
    # mode, where a raw file copy could miss pages still in the -wal sidecar.
    with (
        closing(sqlite3.connect(migrated_template)) as source,
        closing(sqlite3.connect(db_path)) as target,
    ):
        source.backup(target)
    eng = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(eng, "connect", configure_sqlite_connection)
    try:
        yield eng
    finally:
        eng.dispose()
        for suffix in ("", "-wal", "-shm", "-journal"):
            candidate = Path(f"{db_path}{suffix}")
            if candidate.exists():
                candidate.unlink()


@pytest.fixture
def migrated_session(migrated_engine):
    with Session(migrated_engine) as s:
        yield s


@pytest.fixture
def client(request: pytest.FixtureRequest, session):
    """A TestClient wired to the in-memory session and real auth dependencies."""
    _reject_integration_marker(request, "client")
    from fastapi.testclient import TestClient

    from app.core.database import get_session
    from app.main import app

    app.dependency_overrides[get_session] = lambda: session

    c = TestClient(app)
    try:
        yield c
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
def migrated_client(migrated_session):
    """A TestClient wired to the migrated SQLite session and real auth dependencies."""
    from fastapi.testclient import TestClient

    from app.core.database import get_session
    from app.main import app

    app.dependency_overrides[get_session] = lambda: migrated_session

    c = TestClient(app)
    try:
        yield c
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
def authz_client(request: pytest.FixtureRequest, session):
    """Authorisation-unit client with explicit auth override.

    Use only when testing permission gates rather than authentication mechanics.
    Supplies an elevated TOTP session so privileged-permission routes stay
    focused on RBAC (Plan 16 Package 1).
    """
    _reject_integration_marker(request, "authz_client")
    from datetime import timedelta

    from fastapi.testclient import TestClient

    from app.api.deps import _get_current_auth_session, _get_current_user
    from app.core.database import get_session
    from app.core.time import utc_now
    from app.main import app
    from app.models.user import AuthSession
    from app.services.mfa_totp import ASSURANCE_TOTP

    holder: dict = {"user": None}

    def _elevated_session() -> AuthSession:
        user = holder["user"]
        now = utc_now()
        return AuthSession(
            id="authz-override",
            user_id=user.id if user is not None else "unset",
            token_digest="override",
            csrf_token="override",
            assurance_level=ASSURANCE_TOTP,
            assurance_expires_at=now + timedelta(hours=1),
            user_security_version=user.security_version if user is not None else 1,
            last_seen_at=now,
            idle_expires_at=now + timedelta(hours=1),
            expires_at=now + timedelta(hours=8),
        )

    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[_get_current_user] = lambda: holder["user"]
    app.dependency_overrides[_get_current_auth_session] = _elevated_session

    c = TestClient(app)

    def _set_user(user) -> None:
        holder["user"] = user
        if session.exec(select(DatabaseCentre)).first() is not None:
            return
        placement = session.exec(
            select(UserCentreRole).where(UserCentreRole.user_id == user.id)
        ).first()
        centre_id = (
            placement.centre_id
            if placement is not None
            else session.exec(select(Centre.id)).first()
        )
        if centre_id is None:
            return
        session.add(DatabaseCentre(centre_id=centre_id))
        session.commit()

    c.set_user = _set_user  # type: ignore[attr-defined]
    try:
        yield c
    finally:
        app.dependency_overrides.clear()
