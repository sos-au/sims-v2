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


def _log_response(method: str, path: str, status: int, elapsed_ms: int) -> None:
    if status >= 500 or elapsed_ms >= SLOW_REQUEST_MS:
        logger.warning("%s %s %d %dms", method, path, status, elapsed_ms)
    elif path not in QUIET_PATHS:
        logger.info("%s %s %d %dms", method, path, status, elapsed_ms)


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

        # Logs after the last body chunk, not when the app returns: background
        # tasks run after the response is sent and must not count as its time.
        async def send_and_log(message: Message) -> None:
            nonlocal status, logged
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                logged = True
                _log_response(method, path, status, _elapsed_ms(started))

        try:
            await self.app(scope, receive, send_and_log)
        except Exception:
            if not logged:
                logger.warning("%s %s failed after %dms", method, path, _elapsed_ms(started))
            raise
