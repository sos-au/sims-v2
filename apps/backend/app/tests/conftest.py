"""Shared pytest fixtures.

Unit tests run against an in-memory SQLite database created from SQLModel metadata.
Integration tests use a migrated disposable SQLite file.
"""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("APP_ENV", "development")

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import event
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

# Import the full model package so every table is registered on the metadata
# before create_all runs (and FK targets exist).
import app.models  # noqa: F401  (side-effect: metadata registration)
from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.services.auth import seed_rbac

BOUNDARY_MARKERS = {"unit", "integration", "contract", "browser", "runtime"}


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
        yield s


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


@pytest.fixture
def migrated_engine(tmp_path: Path):
    db_path = tmp_path / "sims-integration.db"
    db_url = _sqlite_url(db_path)
    _run_migrations(db_url)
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
    """
    _reject_integration_marker(request, "authz_client")
    from fastapi.testclient import TestClient

    from app.api.deps import _get_current_user
    from app.core.database import get_session
    from app.main import app

    holder: dict = {"user": None}
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[_get_current_user] = lambda: holder["user"]

    c = TestClient(app)
    c.set_user = lambda user: holder.__setitem__("user", user)  # type: ignore[attr-defined]
    try:
        yield c
    finally:
        app.dependency_overrides.clear()
