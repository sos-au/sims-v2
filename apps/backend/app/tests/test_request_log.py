"""Tests for the one-line-per-request log."""

from __future__ import annotations

import logging
import re

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient

from app.core import request_log
from app.core.request_log import RequestLogMiddleware

pytestmark = pytest.mark.unit

demo = FastAPI()
demo.add_middleware(RequestLogMiddleware)


@demo.get("/ok")
def ok() -> dict:
    return {"ok": True}


@demo.get("/unavailable")
def unavailable() -> dict:
    raise HTTPException(status_code=503)


@demo.get("/boom")
def boom() -> dict:
    raise RuntimeError("boom")


@demo.get("/health")
def health() -> dict:
    return {"status": "ok"}


@demo.get("/stream")
def stream() -> StreamingResponse:
    return StreamingResponse(iter([b"a", b"b", b"c"]))


@pytest.fixture
def records(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> pytest.LogCaptureFixture:
    # Alembic's fileConfig (run by migration tests earlier in the session)
    # disables loggers that already exist, this one included.
    monkeypatch.setattr(request_log.logger, "disabled", False)
    caplog.set_level(logging.INFO, logger="sims.request")
    return caplog


def _request_lines(records: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in records.records if r.name == "sims.request"]


def _get(path: str) -> bytes:
    with TestClient(demo, raise_server_exceptions=False) as client:
        return client.get(path).content


def test_logs_method_path_status_and_duration(records) -> None:
    _get("/ok?search=Secret")

    lines = _request_lines(records)
    assert [r.levelno for r in lines] == [logging.INFO]
    assert re.fullmatch(r"GET /ok 200 \d+ms", lines[0].getMessage())
    assert "Secret" not in records.text


def test_encoded_newline_cannot_forge_a_line(records) -> None:
    _get("/ok%0A2026-12-03T09:00:00.000+11:00%20ERROR%20sims.auth:%20fake")

    lines = _request_lines(records)
    assert len(lines) == 1
    assert "\n" not in lines[0].getMessage()
    assert lines[0].getMessage().startswith("GET /ok%0A2026-12-03T09")


def test_server_error_is_a_warning(records) -> None:
    _get("/unavailable")

    lines = _request_lines(records)
    assert [r.levelno for r in lines] == [logging.WARNING]
    assert re.fullmatch(r"GET /unavailable 503 \d+ms", lines[0].getMessage())


def test_exception_logs_failed_line_once(records) -> None:
    _get("/boom")

    lines = _request_lines(records)
    assert [r.levelno for r in lines] == [logging.WARNING]
    assert re.fullmatch(r"GET /boom failed after \d+ms", lines[0].getMessage())


def test_slow_request_is_a_warning(records, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(request_log, "SLOW_REQUEST_MS", 0)

    _get("/ok")

    assert [r.levelno for r in _request_lines(records)] == [logging.WARNING]


def test_health_is_quiet_unless_slow(records, monkeypatch: pytest.MonkeyPatch) -> None:
    _get("/health")
    assert _request_lines(records) == []

    monkeypatch.setattr(request_log, "SLOW_REQUEST_MS", 0)
    _get("/health")
    assert [r.levelno for r in _request_lines(records)] == [logging.WARNING]


def test_streaming_response_logs_once_after_body(records) -> None:
    assert _get("/stream") == b"abc"

    lines = _request_lines(records)
    assert len(lines) == 1
    assert re.fullmatch(r"GET /stream 200 \d+ms", lines[0].getMessage())


def test_main_app_installs_request_log() -> None:
    from app.main import app

    assert any(m.cls is RequestLogMiddleware for m in app.user_middleware)
