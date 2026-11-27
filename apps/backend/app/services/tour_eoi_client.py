"""HTTP client for the tour-eoi integration API (contract v1).

``GET {TOUR_EOI_API_URL}/api/integrations/v1/submissions?location=<location>``
with ``Authorization: Bearer <key>`` — the one outbound call SIMS makes
(Decision 038). The response is parsed with strict pydantic models (every field
required) and validated as a whole before anything is returned, so the caller
never acts on a partial or malformed snapshot. The form's ``questions`` and
each item's ``answers`` are optional (older feeds lack them); answer values are
kept as sent and sanitised by the sync.

Standard library only: redirects are refused, every socket operation has a
timeout, the body is read in chunks under a size cap and an overall deadline.
The transport is injectable (:data:`Fetch`) so tests never touch the network.

Every failure surfaces as :class:`TourEoiError` with a fixed, secret-free
message — exception text (``str(exc)``) is never propagated because it can echo
request details. The API key is additionally scrubbed from every message.
"""

from __future__ import annotations

import http.client
import json
import ssl
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Iterator, Mapping
from datetime import UTC, datetime
from email.message import Message
from typing import IO, Any, Literal, NamedTuple, Optional
from urllib.parse import urlencode

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.core.config import HTTP_TIMEOUT_SECONDS, Settings, settings

SUBMISSIONS_PATH = "/api/integrations/v1/submissions"
ALLOCATION_SUBMISSIONS_PATH = "/api/integrations/v1/allocation/submissions"
FORMAT_ERROR = "tour-eoi response did not match the expected format"
TIMEOUT_ERROR = "sync timed out"
NOT_CONFIGURED_ERROR = "tour-eoi integration is not configured"

# Contract cap is 10,000 rows (~5 MB); anything far beyond that is not a snapshot.
MAX_BODY_BYTES = 20 * 1024 * 1024
_READ_CHUNK_BYTES = 64 * 1024
# Only documented, public diagnostics may cross the trust boundary. Arbitrary
# remote error text can contain credentials (including transformed or old keys).
_SAFE_DETAILS = {
    "Invalid API key",
    "Bearer token required",
    "Integration access is not configured",
    "Not found",
}

# fetch(url, headers, timeout) -> (HTTP status, body chunks). Raises on transport
# failure; a non-2xx response is a status, not an exception.
Fetch = Callable[[str, Mapping[str, str], float], tuple[int, Iterable[bytes]]]


class TourEoiError(Exception):
    """A sync failure whose ``message`` is safe to store, log and show."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class RemoteAnswer(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True)

    question_id: str = Field(min_length=1, max_length=36)
    # bool | str | list[str] per the contract; anything else is dropped by the sync.
    value: Any = None


class RemoteQuestion(BaseModel):
    """One question of the location's form (retired questions included)."""

    model_config = ConfigDict(strict=True, frozen=True)

    id: str = Field(min_length=1, max_length=36)
    form_id: str = Field(max_length=36)
    prompt: str
    question_type: str
    options: list[str]
    position: int
    active: bool


class RemoteSubmission(BaseModel):
    """One verified submission as returned by tour-eoi (contract v1)."""

    model_config = ConfigDict(strict=True, frozen=True)

    identity_mode: Literal["guest", "verified"] = "verified"
    guest_name: str | None = Field(default=None, min_length=1, max_length=200)

    id: str = Field(min_length=1, max_length=36)
    form_id: str = Field(max_length=36)
    # tour-eoi's own limit. Longer than the 64-char mirror column on purpose: one
    # odd reference must not fail the whole snapshot (the sync truncates it and
    # flags it INVALID_REFERENCE — it can never be a SIMS v1 sevadar id).
    external_reference_id: str = Field(max_length=100)
    initials: str = Field(max_length=16)
    access_active: bool
    submitted_at: datetime
    updated_at: datetime
    availability: Optional[Literal["yes", "partial", "no"]]
    unavailable_dates: Optional[list[str]]
    # None = the feed predates answers.
    answers: Optional[list[RemoteAnswer]] = None

    @field_validator("submitted_at", "updated_at")
    @classmethod
    def _aware_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("timestamp must carry a UTC offset")
        return value.astimezone(UTC)


class _SubmissionsResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    location: str
    total: int
    items: list[RemoteSubmission] = Field(max_length=10_000)
    questions: Optional[list[RemoteQuestion]] = None


class Snapshot(NamedTuple):
    items: list[RemoteSubmission]
    # None = the feed predates answers (leave the mirrored questions alone).
    questions: Optional[list[RemoteQuestion]]


# ---------------------------------------------------------------------------
# Default transport (urllib)
# ---------------------------------------------------------------------------


class _RefuseRedirects(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect: the 3xx surfaces as an HTTP status instead."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: Message,
        newurl: str,
    ) -> urllib.request.Request | None:
        return None


def _chunks(response: Any) -> Iterator[bytes]:
    # read1 returns whatever one socket read delivers, so a slow-drip reply still
    # yields often enough for the caller's deadline check (read(n) would block
    # until n bytes arrived).
    read = getattr(response, "read1", None) or response.read
    try:
        while chunk := read(_READ_CHUNK_BYTES):
            yield chunk
    finally:
        response.close()


def urllib_fetch(
    url: str, headers: Mapping[str, str], timeout: float
) -> tuple[int, Iterable[bytes]]:
    """GET *url* with *headers*; redirects refused, certificates verified."""
    opener = urllib.request.build_opener(
        _RefuseRedirects, urllib.request.HTTPSHandler(context=ssl.create_default_context())
    )
    request = urllib.request.Request(url, headers=dict(headers), method="GET")
    try:
        response = opener.open(request, timeout=timeout)
    except urllib.error.HTTPError as error:
        return error.code, (_chunks(error) if error.fp is not None else iter(()))
    return response.status, _chunks(response)


# ---------------------------------------------------------------------------
# Snapshot fetch
# ---------------------------------------------------------------------------


def _secrets(config: Settings) -> list[str]:
    raw = config.TOUR_EOI_API_KEY or ""
    # Longest first; skip trivially short (misconfigured) values that would
    # otherwise mangle every message they happen to occur in.
    candidates = {raw, raw.strip(), config.tour_eoi_api_key}
    return sorted((s for s in candidates if len(s) >= 8), key=len, reverse=True)


def scrub(message: str, config: Settings = settings) -> str:
    """Remove the configured API key (raw or stripped) from *message*."""
    for secret in _secrets(config):
        message = message.replace(secret, "[redacted]")
    return message


def _status_message(code: int, body: bytes) -> str:
    message = f"tour-eoi returned HTTP {code}"
    try:
        detail = json.loads(body).get("detail")
    except Exception:
        detail = None
    if isinstance(detail, str) and detail in _SAFE_DETAILS:
        message += f": {detail}"
    return message


def _check_deadline(deadline: float | None) -> None:
    if deadline is not None and time.monotonic() > deadline:
        raise TourEoiError(TIMEOUT_ERROR)


def _read_body(chunks: Iterable[bytes], deadline: float | None) -> bytes:
    """Read the body in chunks so a slow-drip or oversized reply is bounded."""
    parts: list[bytes] = []
    size = 0
    try:
        for chunk in chunks:
            size += len(chunk)
            if size > MAX_BODY_BYTES:
                raise TourEoiError("tour-eoi response was too large")
            parts.append(chunk)
            _check_deadline(deadline)
    finally:
        close = getattr(chunks, "close", None)
        if callable(close):
            close()
    return b"".join(parts)


def _get(
    url: str,
    key: str,
    location: str,
    include_guests: bool,
    fetch: Fetch,
    deadline: float | None,
) -> tuple[int, bytes]:
    headers = {"Authorization": f"Bearer {key}", "Accept": "application/json"}
    query = urlencode({"location": location})
    try:
        path = ALLOCATION_SUBMISSIONS_PATH if include_guests else SUBMISSIONS_PATH
        status_code, chunks = fetch(f"{url}{path}?{query}", headers, HTTP_TIMEOUT_SECONDS)
        return status_code, _read_body(chunks, deadline)
    except TourEoiError:
        raise
    except (OSError, ValueError, http.client.HTTPException) as exc:
        # URLError, socket timeouts, TLS and protocol errors; never str(exc).
        raise TourEoiError(f"tour-eoi unreachable ({type(exc).__name__})") from None


def _parse(body: bytes, location: str, include_guests: bool) -> Snapshot:
    try:
        payload = _SubmissionsResponse.model_validate_json(body)
    except ValidationError:
        raise TourEoiError(FORMAT_ERROR) from None
    if payload.location != location or payload.total != len(payload.items):
        raise TourEoiError(FORMAT_ERROR)

    # Dedupe by id, keeping the most recently updated copy.
    latest: dict[str, RemoteSubmission] = {}
    for item in payload.items:
        if (item.identity_mode == "guest") != bool(item.guest_name and item.guest_name.strip()):
            raise TourEoiError(FORMAT_ERROR)
        if item.identity_mode == "guest" and (
            not include_guests or item.external_reference_id or item.answers
        ):
            raise TourEoiError(FORMAT_ERROR)
        current = latest.get(item.id)
        if current is None or item.updated_at > current.updated_at:
            latest[item.id] = item
    return Snapshot(list(latest.values()), payload.questions)


def fetch_submissions(
    *,
    location: str | None = None,
    config: Settings = settings,
    fetch: Fetch | None = None,
    deadline: float | None = None,
) -> list[RemoteSubmission]:
    """The submissions of :func:`fetch_snapshot`."""
    return fetch_snapshot(location=location, config=config, fetch=fetch, deadline=deadline).items


def fetch_snapshot(
    *,
    location: str | None = None,
    config: Settings = settings,
    fetch: Fetch | None = None,
    deadline: float | None = None,
) -> Snapshot:
    """Fetch and validate one configured location's full snapshot.

    ``fetch`` replaces the urllib transport (tests); ``deadline`` is an optional
    ``time.monotonic()`` instant after which the fetch aborts with "sync timed
    out". Raises :class:`TourEoiError` on any failure; never returns a partial
    list.
    """
    url = config.tour_eoi_api_url
    key = config.tour_eoi_api_key
    requested_location = location or config.tour_eoi_location
    try:
        configured_locations = {slug for slug, _code in config.tour_eoi_location_centres}
        if (
            not config.tour_eoi_configured
            or not requested_location
            or requested_location not in configured_locations
        ):
            raise TourEoiError(NOT_CONFIGURED_ERROR)
        _check_deadline(deadline)
        status_code, body = _get(
            url,
            key,
            requested_location,
            config.TOUR_EOI_INCLUDE_GUESTS,
            fetch or urllib_fetch,
            deadline,
        )
        if status_code != 200:
            raise TourEoiError(_status_message(status_code, body))
        return _parse(body, requested_location, config.TOUR_EOI_INCLUDE_GUESTS)
    except TourEoiError as exc:
        raise TourEoiError(scrub(exc.message, config)) from None
