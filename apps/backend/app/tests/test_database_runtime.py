"""Tests for database runtime configuration."""

from __future__ import annotations

from contextlib import ExitStack
from pathlib import Path

import pytest
from sqlalchemy import text

from app.core import database

pytestmark = pytest.mark.unit


def test_sqlite_engine_omits_server_pool_liveness_options(monkeypatch: pytest.MonkeyPatch) -> None:
    configured_engine = object()
    calls: list[dict[str, object]] = []
    listeners: list[tuple[object, str, object]] = []

    def fake_create_engine(_db_url: str, **kwargs: object) -> object:
        calls.append(kwargs)
        return configured_engine

    def fake_listen(engine: object, name: str, listener: object) -> None:
        listeners.append((engine, name, listener))

    monkeypatch.setattr(database, "create_engine", fake_create_engine)
    monkeypatch.setattr(database.event, "listen", fake_listen)

    database.create_configured_engine("sqlite:///local.db")

    assert calls == [
        {
            "echo": False,
            "connect_args": {"check_same_thread": False},
            "max_overflow": -1,
        }
    ]
    assert listeners == [(configured_engine, "connect", database.configure_sqlite_connection)]


def test_server_engine_keeps_pool_liveness_options(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, object]] = []

    def fake_create_engine(_db_url: str, **kwargs: object) -> object:
        calls.append(kwargs)
        return object()

    monkeypatch.setattr(database, "create_engine", fake_create_engine)
    monkeypatch.delenv("DB_SSL_CA", raising=False)

    database.create_configured_engine("mysql+pymysql://user:pass@localhost/sims", echo=True)

    assert calls == [
        {
            "echo": True,
            "connect_args": {},
            "pool_pre_ping": True,
            "pool_recycle": 3600,
        }
    ]


def test_app_engine_never_echoes_sql() -> None:
    assert database.settings.APP_ENV == "development"
    assert database.engine.echo is False


def test_sqlite_engine_never_waits_for_a_connection(tmp_path: Path) -> None:
    engine = database.create_configured_engine(f"sqlite:///{tmp_path / 'pool.db'}")
    try:
        with ExitStack() as stack:
            connections = [stack.enter_context(engine.connect()) for _ in range(60)]
            assert all(c.execute(text("SELECT 1")).scalar() == 1 for c in connections)
    finally:
        engine.dispose()
