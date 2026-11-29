"""tour-eoi HTTP client: golden-fixture parsing (with and without answers), strict
validation, error mapping, key hygiene, dedupe, bounded reads, the urllib
transport, and the safe-conversion settings it relies on."""

from __future__ import annotations

import http.client
import http.server
import socket
import threading
import time
import urllib.error
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest

from app.core.config import Settings, settings
from app.services import tour_eoi_client
from app.services.tour_eoi_client import (
    FORMAT_ERROR,
    NOT_CONFIGURED_ERROR,
    TourEoiError,
    fetch_snapshot,
    fetch_submissions,
    urllib_fetch,
)
from app.tests.tour_eoi_support import (
    KEY,
    URL,
    Seen,
    answers_fixture_payload,
    configure,
    fixture_payload,
    item,
    payload,
    raising,
    transport_for,
)

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def _configured(monkeypatch):
    configure(monkeypatch)


def _error(fetch, **kwargs) -> str:
    with pytest.raises(TourEoiError) as caught:
        fetch_submissions(fetch=fetch, **kwargs)
    return caught.value.message


# ---------------------------------------------------------------------------
# Happy path: the golden fixtures parse with the real client
# ---------------------------------------------------------------------------


def test_golden_fixture_parses():
    seen: list[Seen] = []
    items = fetch_submissions(fetch=transport_for(fixture_payload(), seen=seen))

    # The fixture is tour-eoi's own golden response (newest submission first).
    assert [i.external_reference_id for i in items] == ["1188", "4521", "5120", "2307", "3050"]
    by_ref = {i.external_reference_id: i for i in items}
    first, second = by_ref["4521"], by_ref["1188"]
    assert first.id == "6f1c2a9e-1111-4b7e-9c55-6a0f3c1d2e01"
    assert first.initials == "R.K."
    assert first.access_active is True
    assert first.availability == "partial"
    assert first.unavailable_dates == ["Saturday, 27 March 2027", "Tour Week — 21–25 April 2027"]
    # Aware UTC, microseconds preserved.
    assert first.submitted_at == datetime(2026, 9, 14, 3, 12, 45, 123456, tzinfo=UTC)
    assert first.submitted_at.utcoffset().total_seconds() == 0
    assert first.updated_at == datetime(2026, 9, 20, 9, 30, 0, tzinfo=UTC)
    assert second.availability == "yes"
    assert second.unavailable_dates == []
    assert second.updated_at == datetime(2026, 9, 15, 8, 0, 0, tzinfo=UTC)
    assert by_ref["5120"].access_active is False
    # Not recorded: both null, distinct from "no dates unavailable" ([]).
    assert (by_ref["3050"].availability, by_ref["3050"].unavailable_dates) == (None, None)
    # The feed predates answers.
    assert all(i.answers is None for i in items)

    (request,) = seen
    assert request.url == f"{URL}/api/integrations/v1/submissions?location=melbourne"
    assert request.headers["Authorization"] == f"Bearer {KEY}"
    assert request.headers["Accept"] == "application/json"
    assert request.timeout == 15


def test_golden_answers_fixture_parses_questions_and_answers():
    snapshot = fetch_snapshot(fetch=transport_for(answers_fixture_payload()))

    assert snapshot.questions is not None
    assert [q.position for q in snapshot.questions] == [-1, 0, 1, 2, 3, 4, 5, 6]
    by_id = {q.id: q for q in snapshot.questions}
    retired = by_id["20000000-0000-0000-0000-000000000007"]
    assert (retired.active, retired.question_type) == (False, "yes_no")
    assert by_id["20000000-0000-0000-0000-000000000005"].question_type == "long_text"
    assert by_id["20000000-0000-0000-0000-000000000008"].prompt == "Mobile Number"
    assert all(q.options == [] for q in snapshot.questions)

    items = {i.external_reference_id: i for i in snapshot.items}
    assert len(items) == 5
    raj = items["4521"]
    assert raj.answers is not None
    answers = {a.question_id: a.value for a in raj.answers}
    assert answers["20000000-0000-0000-0000-000000000001"] is False
    assert answers["20000000-0000-0000-0000-000000000005"] == (
        "Can only help on the Friday evening."
    )
    assert answers["20000000-0000-0000-0000-000000000008"] == "0491 570 156"
    # An answer to the retired question is still carried.
    old = {a.question_id: a.value for a in items["2307"].answers or []}
    assert old["20000000-0000-0000-0000-000000000007"] is False


def test_offset_timestamps_are_converted_to_utc():
    row = item(1, "12", "AB", submitted_at="2026-09-14T13:12:45+10:00")
    (parsed,) = fetch_submissions(fetch=transport_for(payload([row])))
    assert parsed.submitted_at == datetime(2026, 9, 14, 3, 12, 45, tzinfo=UTC)
    assert parsed.submitted_at.tzinfo is UTC


def test_null_availability_and_dates_mean_not_recorded():
    row = item(1, "12", "AB", availability=None)
    row["unavailable_dates"] = None
    (parsed,) = fetch_submissions(fetch=transport_for(payload([row])))
    assert parsed.availability is None
    assert parsed.unavailable_dates is None


def test_duplicate_ids_keep_latest_update():
    older = item(1, "12", "AB", availability="no", updated_at="2026-09-14T00:00:00Z")
    newer = item(1, "12", "AB", availability="yes", updated_at="2026-09-15T00:00:00Z")
    (parsed,) = fetch_submissions(fetch=transport_for(payload([newer, older])))
    assert parsed.availability == "yes"
    (parsed,) = fetch_submissions(fetch=transport_for(payload([older, newer])))
    assert parsed.availability == "yes"


def test_configured_location_is_requested_and_checked(monkeypatch):
    monkeypatch.setattr(settings, "TOUR_EOI_LOCATION", " Perth ")
    seen: list[Seen] = []
    body = {**payload([item(1, "12", "AB")]), "location": "perth"}
    (parsed,) = fetch_submissions(fetch=transport_for(body, seen=seen))
    assert parsed.external_reference_id == "12"
    assert seen[0].url.endswith("/api/integrations/v1/submissions?location=perth")
    assert _error(transport_for(payload([]))) == FORMAT_ERROR  # "melbourne" != "perth"


def test_explicit_configured_location_is_requested(monkeypatch):
    monkeypatch.setattr(
        settings,
        "TOUR_EOI_LOCATION_CENTRES",
        "melbourne:MEL,perth:PER",
    )
    seen: list[Seen] = []
    body = {**payload([item(1, "12", "AB")]), "location": "perth"}

    (parsed,) = fetch_submissions(
        location="perth",
        fetch=transport_for(body, seen=seen),
    )

    assert parsed.external_reference_id == "12"
    assert seen[0].url.endswith("/api/integrations/v1/submissions?location=perth")


# ---------------------------------------------------------------------------
# Error mapping — fixed messages only
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "status_code, body, expected",
    [
        (401, {"detail": "Invalid API key"}, "tour-eoi returned HTTP 401: Invalid API key"),
        (
            401,
            {"detail": "Bearer token required"},
            "tour-eoi returned HTTP 401: Bearer token required",
        ),
        (
            503,
            {"detail": "Integration access is not configured"},
            "tour-eoi returned HTTP 503: Integration access is not configured",
        ),
        (404, {"detail": "Not found"}, "tour-eoi returned HTTP 404: Not found"),
        (429, {"detail": "x" * 500}, "tour-eoi returned HTTP 429"),  # long detail dropped
        (422, {"detail": [{"loc": ["query"], "msg": "bad"}]}, "tour-eoi returned HTTP 422"),
        (500, {"detail": "line\nbreak"}, "tour-eoi returned HTTP 500"),  # not printable
        (500, ["not", "an", "object"], "tour-eoi returned HTTP 500"),
        (302, None, "tour-eoi returned HTTP 302"),  # a redirect is never followed
    ],
)
def test_http_status_errors(status_code, body, expected):
    assert _error(transport_for(body, status_code)) == expected


def test_non_json_error_body():
    assert _error(transport_for(raw=b"<html>oops</html>", status_code=502)) == (
        "tour-eoi returned HTTP 502"
    )


@pytest.mark.parametrize(
    "exc",
    [
        urllib.error.URLError(f"boom {KEY}"),
        TimeoutError(f"timed out {KEY}"),
        ConnectionResetError(f"reset {KEY}"),
        http.client.RemoteDisconnected(f"closed {KEY}"),
        socket.gaierror(f"dns {KEY}"),
        ValueError(f"unknown url type {KEY}"),
    ],
)
def test_transport_errors(exc):
    assert _error(raising(exc)) == f"tour-eoi unreachable ({type(exc).__name__})"


def test_transport_error_while_reading_the_body():
    def chunks() -> Iterator[bytes]:
        yield b'{"location": "melbourne", '
        raise TimeoutError(f"read timed out {KEY}")

    def fetch(url, headers, timeout):
        return 200, chunks()

    assert _error(fetch) == "tour-eoi unreachable (TimeoutError)"


def _missing_field() -> dict:
    body = payload([item(1, "12", "AB")])
    del body["items"][0]["access_active"]
    return body


def _null_required() -> dict:
    body = payload([item(1, "12", "AB")])
    body["items"][0]["initials"] = None
    return body


def _field(name: str, value) -> dict:
    body = payload([item(1, "12", "AB")])
    body["items"][0][name] = value
    return body


def _broken_question() -> dict:
    body = answers_fixture_payload()
    del body["questions"][0]["prompt"]
    return body


def _broken_answer() -> dict:
    body = answers_fixture_payload()
    body["items"][0]["answers"][0]["question_id"] = ""
    return body


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(_missing_field(), id="missing-field"),
        pytest.param(_null_required(), id="null-required"),
        pytest.param(payload([item(1, "12", "AB")], total=3), id="total-mismatch"),
        pytest.param({**payload([]), "location": "perth"}, id="wrong-location"),
        pytest.param({"total": 0, "items": []}, id="missing-location"),
        pytest.param(_field("submitted_at", "2026-09-14T03:12:45"), id="naive-timestamp"),
        pytest.param(_field("availability", "maybe"), id="bad-availability"),
        pytest.param(_field("access_active", "true"), id="string-bool"),
        pytest.param(_field("unavailable_dates", "Sat 27 March"), id="dates-not-list"),
        pytest.param(_field("initials", "X" * 17), id="initials-too-long"),
        pytest.param(_field("external_reference_id", "1" * 101), id="reference-too-long"),
        pytest.param(_field("id", ""), id="empty-id"),
        pytest.param(_broken_question(), id="question-missing-prompt"),
        pytest.param(_broken_answer(), id="answer-empty-question-id"),
        pytest.param([], id="not-an-object"),
    ],
)
def test_malformed_payloads(body):
    assert _error(transport_for(body)) == FORMAT_ERROR


def test_malformed_json():
    assert _error(transport_for(raw=b'{"location": "melbourne", "total": ')) == FORMAT_ERROR


def test_oversized_body_is_rejected(monkeypatch):
    monkeypatch.setattr(tour_eoi_client, "MAX_BODY_BYTES", 64)
    closed: list[bool] = []

    def chunks() -> Iterator[bytes]:
        try:
            while True:
                yield b"x" * 40
        finally:
            closed.append(True)

    def fetch(url, headers, timeout):
        return 200, chunks()

    assert _error(fetch) == "tour-eoi response was too large"
    assert closed == [True]


def test_deadline_already_passed():
    message = _error(transport_for(fixture_payload()), deadline=time.monotonic() - 1)
    assert message == "sync timed out"


def test_deadline_passes_while_reading_the_body():
    def chunks() -> Iterator[bytes]:
        yield b'{"location": '
        time.sleep(0.2)
        yield b'"melbourne", "total": 0, "items": []}'

    def fetch(url, headers, timeout):
        return 200, chunks()

    assert _error(fetch, deadline=time.monotonic() + 0.1) == "sync timed out"


def test_unconfigured(monkeypatch):
    configure(monkeypatch, key="")
    assert _error(transport_for(fixture_payload())) == NOT_CONFIGURED_ERROR


def test_short_invalid_key_does_not_mangle_messages(monkeypatch):
    configure(monkeypatch, key="e")  # malformed -> unconfigured; "e" is in the message
    assert _error(transport_for(fixture_payload())) == "tour-eoi integration is not configured"


def test_key_with_trailing_space_is_used_stripped_and_untrusted_detail_is_dropped(monkeypatch):
    configure(monkeypatch, key=KEY + " ")
    assert settings.tour_eoi_api_key == KEY
    seen: list[Seen] = []
    message = _error(transport_for({"detail": f"bad {KEY}"}, 401, seen=seen))
    assert seen[0].headers["Authorization"] == f"Bearer {KEY}"
    assert KEY not in message
    assert message == "tour-eoi returned HTTP 401"


# ---------------------------------------------------------------------------
# The urllib transport against a local HTTP server
# ---------------------------------------------------------------------------


class _Handler(http.server.BaseHTTPRequestHandler):
    seen: list[tuple[str, str | None]] = []

    def do_GET(self) -> None:
        _Handler.seen.append((self.path, self.headers.get("Authorization")))
        if self.path.startswith("/redirect"):
            self.send_response(302)
            self.send_header("Location", "/elsewhere")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path.startswith("/slow"):
            # A slow-drip body: one byte every 50 ms.
            self.send_response(200)
            self.send_header("Content-Length", "60")
            self.end_headers()
            try:
                for _ in range(60):
                    self.wfile.write(b" ")
                    self.wfile.flush()
                    time.sleep(0.05)
            except OSError:
                pass  # the client gave up
            return
        if self.path.startswith("/denied"):
            body = b'{"detail": "Invalid API key"}'
            self.send_response(401)
        else:
            body = b'{"ok": true}'
            self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


@pytest.fixture
def local_server() -> Iterator[str]:
    _Handler.seen = []
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_urllib_transport_sends_headers_and_reads_body(local_server):
    status_code, chunks = urllib_fetch(
        f"{local_server}/ok?location=melbourne", {"Authorization": f"Bearer {KEY}"}, 5
    )
    assert (status_code, b"".join(chunks)) == (200, b'{"ok": true}')
    assert _Handler.seen == [("/ok?location=melbourne", f"Bearer {KEY}")]


def test_urllib_transport_returns_http_errors_as_statuses(local_server):
    status_code, chunks = urllib_fetch(f"{local_server}/denied", {}, 5)
    assert (status_code, b"".join(chunks)) == (401, b'{"detail": "Invalid API key"}')


def test_urllib_transport_never_follows_redirects(local_server):
    status_code, chunks = urllib_fetch(f"{local_server}/redirect", {}, 5)
    assert status_code == 302
    assert b"".join(chunks) == b""
    assert [path for path, _ in _Handler.seen] == ["/redirect"]


def test_slow_drip_body_is_cut_off_by_the_deadline(local_server, monkeypatch):
    monkeypatch.setattr(settings, "APP_ENV", "development")
    monkeypatch.setattr(settings, "TOUR_EOI_API_URL", f"{local_server}/slow")
    started = time.monotonic()
    with pytest.raises(TourEoiError) as caught:
        fetch_submissions(deadline=time.monotonic() + 0.3)
    assert caught.value.message == "sync timed out"
    # Bounded by the deadline, not by the 3 s the server would take.
    assert time.monotonic() - started < 2


def test_urllib_transport_connection_refused_is_unreachable(monkeypatch):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    monkeypatch.setattr(settings, "APP_ENV", "development")
    monkeypatch.setattr(settings, "TOUR_EOI_API_URL", f"http://127.0.0.1:{port}")
    with pytest.raises(TourEoiError) as caught:
        fetch_submissions()
    assert caught.value.message == "tour-eoi unreachable (URLError)"


# ---------------------------------------------------------------------------
# Settings: safe conversion, never raising
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw, expected",
    [
        (KEY, KEY),
        (f"  {KEY}\n", KEY),
        ("teoi_" + "a1" * 32, "teoi_" + "a1" * 32),  # 64 hex chars (openssl rand -hex 32)
        ("teoi_" + "A" * 32, "teoi_" + "A" * 32),
        ("teoi_" + "A" * 128, "teoi_" + "A" * 128),
        ("teoi_" + "A" * 31, ""),
        ("teoi_" + "A" * 129, ""),
        ("xoxo_" + "A" * 43, ""),
        ("teoi_" + "A" * 42 + "!", ""),
        ("teoi_" + "A" * 20 + " " + "A" * 22, ""),
        ("@Microsoft.KeyVault(VaultName=v;SecretName=s)", ""),
        ("", ""),
    ],
)
def test_api_key_property(monkeypatch, raw, expected):
    monkeypatch.setattr(settings, "TOUR_EOI_API_KEY", raw)
    assert settings.tour_eoi_api_key == expected


def test_api_key_is_not_in_settings_repr(monkeypatch):
    monkeypatch.setattr(settings, "TOUR_EOI_API_KEY", KEY)
    assert KEY not in repr(settings)


@pytest.mark.parametrize(
    "app_env, raw, expected",
    [
        ("production", "https://eoi.example.test/", "https://eoi.example.test"),
        ("production", " https://eoi.example.test ", "https://eoi.example.test"),
        ("production", "https://eoi.example.test/base/", "https://eoi.example.test/base"),
        ("production", "http://eoi.example.test", ""),
        ("production", "http://localhost:8001", ""),
        # Plain http only for a localhost tour-eoi in development (fail closed).
        ("test", "http://localhost:8001", ""),
        ("development", "http://eoi.example.test", ""),
        ("development", "http://localhost:8001/", "http://localhost:8001"),
        ("development", "http://127.0.0.1:8001", "http://127.0.0.1:8001"),
        ("development", "https://eoi.example.test", "https://eoi.example.test"),
        ("development", "ftp://eoi.example.test", ""),
        ("development", "https://", ""),
        ("production", "https://user:pass@eoi.example.test", ""),
        ("production", "https://eoi.example.test/?x=1", ""),
        ("production", "https://eoi.example.test:99999", ""),
        ("production", "", ""),
    ],
)
def test_api_url_property(monkeypatch, app_env, raw, expected):
    monkeypatch.setattr(settings, "APP_ENV", app_env)
    monkeypatch.setattr(settings, "TOUR_EOI_API_URL", raw)
    assert settings.tour_eoi_api_url == expected


def test_configured_needs_url_key_and_location(monkeypatch):
    assert settings.tour_eoi_configured is True
    monkeypatch.setattr(settings, "TOUR_EOI_LOCATION", "Melbourne Central!")
    assert settings.tour_eoi_location == ""
    assert settings.tour_eoi_configured is False
    configure(monkeypatch)
    monkeypatch.setattr(settings, "TOUR_EOI_API_URL", "")
    assert settings.tour_eoi_configured is False


def test_centre_code_is_normalised(monkeypatch):
    monkeypatch.setattr(settings, "TOUR_EOI_CENTRE_CODE", " mel ")
    assert settings.tour_eoi_centre_code == "MEL"


@pytest.mark.parametrize(
    "raw, expected",
    [
        (
            " melbourne:MEL, sydney:syd ",
            (("melbourne", "MEL"), ("sydney", "SYD")),
        ),
        ("melbourne:MEL,melbourne:SYD", ()),
        ("sydney:SYD,sydney-regional:SYD", (("sydney", "SYD"), ("sydney-regional", "SYD"))),
        ("melbourne", ()),
        ("Melbourne Central:MEL", ()),
        ("melbourne:CENTRE-CODE-TOO-LONG", ()),
    ],
)
def test_location_centre_map_is_validated(monkeypatch, raw, expected):
    monkeypatch.setattr(settings, "TOUR_EOI_LOCATION_CENTRES", raw)
    assert settings.tour_eoi_location_centres == expected


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("true", True),
        ("TRUE", True),
        ("1", True),
        (" yes ", True),
        ("false", False),
        ("0", False),
        ("on", False),
        ("maybe", False),
        ("", False),
    ],
)
def test_sync_enabled_from_environment(monkeypatch, raw, expected):
    monkeypatch.setenv("TOUR_EOI_SYNC_ENABLED", raw)
    loaded = Settings(_env_file=None)
    assert loaded.tour_eoi_sync_enabled is expected


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("180", 180),
        ("60", 60),
        ("15", 15),
        ("5", 15),
        ("99999", 1440),
        ("abc", 180),
        ("", 180),
        ("12.5", 180),
    ],
)
def test_interval_from_environment(monkeypatch, raw, expected):
    monkeypatch.setenv("TOUR_EOI_INTERVAL_MINUTES", raw)
    loaded = Settings(_env_file=None)
    assert loaded.tour_eoi_interval_minutes == expected


def test_defaults_leave_the_integration_off(monkeypatch):
    for name in (
        "TOUR_EOI_API_URL",
        "TOUR_EOI_API_KEY",
        "TOUR_EOI_LOCATION_CENTRES",
        "TOUR_EOI_LOCATION",
        "TOUR_EOI_CENTRE_CODE",
        "TOUR_EOI_SYNC_ENABLED",
        "TOUR_EOI_INTERVAL_MINUTES",
    ):
        monkeypatch.delenv(name, raising=False)
    loaded = Settings(_env_file=None)
    assert loaded.tour_eoi_configured is False
    assert loaded.tour_eoi_sync_enabled is False
    assert loaded.tour_eoi_interval_minutes == 180
    assert (loaded.tour_eoi_location, loaded.tour_eoi_centre_code) == ("melbourne", "MEL")
