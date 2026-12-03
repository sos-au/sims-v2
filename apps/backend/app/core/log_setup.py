"""One log format for every deployment.

Standard library only: the packaged app imports this before its frozen
start-up has set the environment that app settings read.
"""

import faulthandler
import logging
import signal
import sys
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


class IsoTimeFormatter(logging.Formatter):
    """Local time with milliseconds and offset, so lines read the same in any zone."""

    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:
        return (
            datetime.fromtimestamp(record.created).astimezone().isoformat(timespec="milliseconds")
        )


def configure_logging(level: str, log_file: Path | None = None) -> None:
    handlers: list[logging.Handler] = []
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    if log_file is not None:
        handlers.append(
            RotatingFileHandler(
                log_file,
                maxBytes=10 * 1024 * 1024,
                backupCount=5,
                encoding="utf-8",
            )
        )
    formatter = IsoTimeFormatter(LOG_FORMAT)
    for handler in handlers:
        handler.setFormatter(formatter)
    logging.basicConfig(level=level, handlers=handlers, force=True)
    # fpdf2 subsets fonts for every PDF, and fontTools then writes about 100 INFO
    # lines, glyph lists included, that would bury the request lines.
    logging.getLogger("fontTools").setLevel(logging.WARNING)


def register_thread_dump() -> bool:
    """`kill -USR1` prints every thread's stack to stderr, so a stuck server can be read live."""
    if not hasattr(signal, "SIGUSR1"):
        return False
    faulthandler.register(signal.SIGUSR1, all_threads=True)
    return True
