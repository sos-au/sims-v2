"""Tests for the /health database check."""

from __future__ import annotations

import logging

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.core.database import get_session
from app.main import app

pytestmark = pytest.mark.unit


class _RecordingSession:
    def __init__(self) -> None:
        self.statements: list[str] = []

    def execute(self, statement: object) -> None:
        self.statements.append(str(statement))


class _LockedSession:
    def execute(self, statement: object) -> None:
        raise OperationalError("SELECT 1", {}, Exception("database is locked"))


@pytest.fixture
def health_client():
    def _client(db: object) -> TestClient:
        app.dependency_overrides[get_session] = lambda: db
        return TestClient(app)

    try:
        yield _client
    finally:
        app.dependency_overrides.clear()


def test_health_runs_a_database_query(client, health_client) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "sims-backend"}

    db = _RecordingSession()
    assert health_client(db).get("/health").status_code == 200
    assert db.statements == ["SELECT 1"]


def test_health_reports_database_failure(
    health_client, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Alembic's fileConfig (run by migration tests earlier in the session)
    # disables loggers that already exist, this one included.
    monkeypatch.setattr(logging.getLogger("sims.health"), "disabled", False)
    caplog.set_level(logging.WARNING, logger="sims.health")

    response = health_client(_LockedSession()).get("/health")

    assert response.status_code == 503
    assert response.json() == {"detail": "Database unavailable"}
    warnings = [r for r in caplog.records if r.name == "sims.health"]
    assert len(warnings) == 1
    assert warnings[0].levelno == logging.WARNING
    assert "OperationalError" in warnings[0].getMessage()
