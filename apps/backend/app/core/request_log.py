"""One log line per HTTP request: method, path, status and time taken.

Query strings, headers and bodies are never logged: they can hold names,
search terms and session cookies.
"""

import logging
import time
from urllib.parse import quote

from starlette.types import ASGIApp, Message, Receive, Scope, Send

SLOW_REQUEST_MS = 2000
QUIET_PATHS = frozenset({"/health"})

logger = logging.getLogger("sims.request")


def _elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _log_response(method: str, path: str, status: int, elapsed_ms: int, note: str) -> None:
    if status >= 500 or elapsed_ms >= SLOW_REQUEST_MS:
        logger.warning("%s %s %d %dms%s", method, path, status, elapsed_ms, note)
    elif path not in QUIET_PATHS:
        logger.info("%s %s %d %dms%s", method, path, status, elapsed_ms, note)


class RequestLogMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        # The path arrives percent-decoded; quoting stops an encoded newline from
        # writing a second, forged log line.
        method, path = scope["method"], quote(scope["path"])
        started = time.perf_counter()
        status = 0
        logged = False
        client_left = False
        body_sent = False

        # uvicorn speaks ASGI 2.3: send() after a disconnect returns without an
        # error, so http.disconnect from receive is the only sign that the client
        # left. The app waits on receive only while it still has chunks to send.
        # So a download sent as one part, or a stop in the last buffered part,
        # gets no note.
        # A finished download gets no note only because no route sets
        # Content-Length: the client then sees the end only in the last message.
        # With Content-Length, the client can close after the last byte, before
        # that message, and a finished download can get the note.
        async def receive_and_watch() -> Message:
            nonlocal client_left
            message = await receive()
            if message["type"] == "http.disconnect":
                client_left = True
            return message

        # Logs after the last body chunk, not when the app returns: background
        # tasks run after the response is sent and must not count as its time.
        async def send_and_log(message: Message) -> None:
            nonlocal status, logged, body_sent
            if message["type"] == "http.response.start":
                status = message["status"]
            # The server drops a HEAD body, so it never counts as sent.
            elif (
                message["type"] == "http.response.body" and message.get("body") and method != "HEAD"
            ):
                body_sent = True
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                logged = True
                note = " client left early" if client_left and body_sent else ""
                _log_response(method, path, status, _elapsed_ms(started), note)

        try:
            await self.app(scope, receive_and_watch, send_and_log)
        except Exception:
            if not logged:
                logger.warning("%s %s failed after %dms", method, path, _elapsed_ms(started))
            raise
        else:
            # Without a BaseHTTPMiddleware layer, a stopped stream returns with no
            # last body message, so the line is written here instead.
            if not logged and status:
                note = " client left early" if client_left and body_sent else ""
                _log_response(method, path, status, _elapsed_ms(started), note)
