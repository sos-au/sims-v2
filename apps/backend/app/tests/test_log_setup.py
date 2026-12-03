"""Tests for the shared log format and LOG_LEVEL."""

from __future__ import annotations

import logging
import re
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.log_setup import LOG_FORMAT, IsoTimeFormatter, configure_logging

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("root_logging")]


def test_formatter_writes_iso_time_with_offset() -> None:
    record = logging.LogRecord("sims.test", logging.INFO, __file__, 1, "hello", None, None)

    line = IsoTimeFormatter(LOG_FORMAT).format(record)

    assert re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}[+-]\d{2}:\d{2} INFO sims\.test: hello", line
    )


def test_configure_logging_writes_rotating_file(tmp_path: Path) -> None:
    log_file = tmp_path / "sims-backend.log"

    configure_logging("INFO", log_file)
    logging.getLogger("sims.test").info("hello")

    file_handlers = [h for h in logging.getLogger().handlers if isinstance(h, RotatingFileHandler)]
    assert [(h.maxBytes, h.backupCount) for h in file_handlers] == [(10 * 1024 * 1024, 5)]
    file_handlers[0].flush()
    assert " INFO sims.test: hello" in log_file.read_text(encoding="utf-8")


def test_configure_logging_skips_console_without_stderr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "stderr", None)

    configure_logging("INFO", tmp_path / "sims-backend.log")

    assert [type(h) for h in logging.getLogger().handlers] == [RotatingFileHandler]


def test_configure_logging_sets_level() -> None:
    configure_logging("WARNING")

    assert logging.getLogger().level == logging.WARNING
    assert all(isinstance(h.formatter, IsoTimeFormatter) for h in logging.getLogger().handlers)


def test_log_level_accepts_lower_case() -> None:
    settings = Settings.model_validate({"APP_ENV": "development", "LOG_LEVEL": " debug "})

    assert settings.LOG_LEVEL == "DEBUG"


def test_log_level_rejects_unknown_value() -> None:
    with pytest.raises(ValidationError, match="LOG_LEVEL"):
        Settings.model_validate({"APP_ENV": "development", "LOG_LEVEL": "verbose"})


def test_configure_logging_quietens_font_subsetting(monkeypatch: pytest.MonkeyPatch) -> None:
    # Alembic's fileConfig (run by migration tests earlier in the session)
    # disables loggers that already exist, this one included.
    monkeypatch.setattr(logging.getLogger("fontTools.subset"), "disabled", False)
    configure_logging("DEBUG")

    assert not logging.getLogger("fontTools.subset").isEnabledFor(logging.INFO)
    assert logging.getLogger("fontTools.subset").isEnabledFor(logging.WARNING)
