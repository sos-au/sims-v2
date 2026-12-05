"""Tests for the one-line-per-request log."""

from __future__ import annotations

import asyncio
import logging
import re
import socket
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import contextmanager

import pytest
import uvicorn
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient
from starlette.types import Message, Receive, Scope, Send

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


def test_app_that_sends_no_response_writes_no_line(records) -> None:
    async def silent(scope: Scope, receive: Receive, send: Send) -> None:
        return None

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: Message) -> None:
        pytest.fail("The app sent a message.")

    scope: Scope = {"type": "http", "method": "GET", "path": "/silent"}
    asyncio.run(RequestLogMiddleware(silent)(scope, receive, send))

    assert _request_lines(records) == []


def test_main_app_installs_request_log() -> None:
    from app.main import app

    assert any(m.cls is RequestLogMiddleware for m in app.user_middleware)


# A real server, because the disconnect signal depends on uvicorn. The stack is
# the same as app/main.py: the request log outside one @app.middleware layer.
WAIT_SECONDS = 5
CHUNK = b"x" * 1000

served = FastAPI()


@served.middleware("http")
async def pass_through(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    return await call_next(request)


@served.api_route("/download", methods=["GET", "HEAD"])
async def download() -> StreamingResponse:
    async def chunks() -> AsyncIterator[bytes]:
        for _ in range(20):
            yield CHUNK
            await asyncio.sleep(0.05)

    return StreamingResponse(chunks(), media_type="application/octet-stream")


served.add_middleware(RequestLogMiddleware)

# No @app.middleware layer: nothing else sends the last body message.
bare = FastAPI()
bare.add_api_route("/download", download, methods=["GET", "HEAD"])
bare.add_middleware(RequestLogMiddleware)


@contextmanager
def _serve(http: str, app: FastAPI = served) -> Iterator[int]:
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=0,
        http=http,
        ws="none",
        lifespan="off",
        log_config=None,
        timeout_graceful_shutdown=WAIT_SECONDS,
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + WAIT_SECONDS
        while not server.started:
            assert time.monotonic() < deadline, "The test server did not start."
            time.sleep(0.01)
        yield server.servers[0].sockets[0].getsockname()[1]
    finally:
        # Shutdown waits for the request task, so its log line is written first.
        server.should_exit = True
        thread.join(WAIT_SECONDS * 2)
    assert not thread.is_alive(), "The test server did not stop."


def _fetch(port: int, method: str, until: bytes | None) -> bytes:
    """Read until `until` arrives, or to the end when it is None, then close."""
    request = f"{method} /download HTTP/1.1\r\nHost: test\r\nConnection: close\r\n\r\n"
    deadline = time.monotonic() + WAIT_SECONDS
    received = b""
    connect_timeout = max(deadline - time.monotonic(), 0.01)
    failure = f"The {method} response did not arrive in {WAIT_SECONDS}s."
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=connect_timeout) as sock:
            sock.sendall(request.encode())
            while (left := deadline - time.monotonic()) > 0:
                sock.settimeout(max(left, 0.01))
                data = sock.recv(65536)
                received += data
                if not data or (until is not None and until in received):
                    return received
    except TimeoutError:
        pytest.fail(failure)
    pytest.fail(failure)


@pytest.mark.parametrize("http", ["httptools", "h11"])
def test_stopped_download_is_marked_client_left_early(records, http: str) -> None:
    with _serve(http) as port:
        _fetch(port, "GET", until=CHUNK)

    lines = _request_lines(records)
    assert len(lines) == 1
    assert re.fullmatch(r"GET /download 200 \d+ms client left early", lines[0].getMessage())


@pytest.mark.parametrize("http", ["httptools", "h11"])
def test_finished_download_is_not_marked(records, http: str) -> None:
    with _serve(http) as port:
        body = _fetch(port, "GET", until=None)

    assert body.endswith(b"\r\n0\r\n\r\n")
    lines = _request_lines(records)
    assert len(lines) == 1
    assert re.fullmatch(r"GET /download 200 \d+ms", lines[0].getMessage())


@pytest.mark.parametrize("http", ["httptools", "h11"])
def test_head_request_is_not_marked(records, http: str) -> None:
    with _serve(http) as port:
        _fetch(port, "HEAD", until=b"\r\n\r\n")

    lines = _request_lines(records)
    assert len(lines) == 1
    assert re.fullmatch(r"HEAD /download 200 \d+ms", lines[0].getMessage())


@pytest.mark.parametrize("http", ["httptools", "h11"])
def test_stopped_download_without_middleware_layer_is_marked(records, http: str) -> None:
    with _serve(http, bare) as port:
        _fetch(port, "GET", until=CHUNK)

    lines = _request_lines(records)
    assert len(lines) == 1
    assert re.fullmatch(r"GET /download 200 \d+ms client left early", lines[0].getMessage())
