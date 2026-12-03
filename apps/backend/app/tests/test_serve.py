"""Tests for the Docker entry point."""

from __future__ import annotations

import faulthandler
import signal

import pytest

from app import serve
from app.core.config import settings
from app.core.log_setup import register_thread_dump

pytestmark = pytest.mark.runtime


def test_serve_starts_uvicorn_with_shared_logging(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, tuple, dict]] = []
    monkeypatch.setattr(serve, "configure_logging", lambda *a, **k: calls.append(("logging", a, k)))
    monkeypatch.setattr(serve, "register_thread_dump", lambda *a, **k: calls.append(("dump", a, k)))
    monkeypatch.setattr(serve.uvicorn, "run", lambda *a, **k: calls.append(("run", a, k)))

    serve.main()

    assert calls == [
        ("logging", (settings.LOG_LEVEL,), {}),
        ("dump", (), {}),
        (
            "run",
            ("app.main:app",),
            {
                "host": settings.BIND_HOST,
                "port": settings.BIND_PORT,
                "log_config": None,
                "access_log": False,
                "limit_concurrency": 200,
            },
        ),
    ]


def test_thread_dump_registration_matches_platform() -> None:
    try:
        assert register_thread_dump() is hasattr(signal, "SIGUSR1")
    finally:
        if hasattr(signal, "SIGUSR1"):
            faulthandler.unregister(signal.SIGUSR1)
