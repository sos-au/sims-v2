import logging
import os
import subprocess
import sys
from io import BytesIO
from logging.handlers import RotatingFileHandler
from pathlib import Path
from unittest.mock import patch

import pytest

import run_backend
from app.core.log_setup import IsoTimeFormatter
from run_backend import (
    MAX_FRONTEND_LOG_BYTES,
    instance_lock,
    relay_frontend_log,
    write_cli_output,
    write_sqlite_version,
)

pytestmark = pytest.mark.runtime


def test_instance_lock_rejects_second_runtime(tmp_path: Path):
    with instance_lock(tmp_path):
        with pytest.raises(RuntimeError, match="another SIMS instance"):
            with instance_lock(tmp_path):
                pass


def test_frontend_log_relay_is_bounded(tmp_path: Path):
    log_path = tmp_path / "frontend.log"

    relay_frontend_log(BytesIO(b"x" * (MAX_FRONTEND_LOG_BYTES + 1)), log_path)

    assert 0 < log_path.stat().st_size <= MAX_FRONTEND_LOG_BYTES


def test_cli_output_writes_when_console_is_hidden():
    writes: list[tuple[int, bytes]] = []
    with patch(
        "run_backend.os.write", side_effect=lambda fd, payload: writes.append((fd, payload))
    ):
        write_cli_output("3.53.4")

    assert writes == [(1, b"3.53.4\n")]


def test_sqlite_version_can_write_to_explicit_output_file(tmp_path: Path, monkeypatch):
    output = tmp_path / "sqlite-version.txt"
    monkeypatch.setenv("SIMS_SQLITE_VERSION_OUTPUT", str(output))

    write_sqlite_version("3.53.4")

    assert output.read_text(encoding="utf-8") == "3.53.4\n"


def test_frozen_startup_leaves_origins_to_config_files(tmp_path: Path, monkeypatch):
    # An environment value beats sims-config.env and .env, so startup must not
    # supply its own PUBLIC_APP_ORIGIN or ALLOWED_ORIGINS default.
    for name in ("PUBLIC_APP_ORIGIN", "ALLOWED_ORIGINS", "BIND_HOST", "BIND_PORT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SIMS_FRONTEND_PORT", "3000")
    monkeypatch.setattr(run_backend, "DATA_DIR", tmp_path)
    monkeypatch.setattr(run_backend, "configure_logging", lambda _: None)

    lock = run_backend.prepare_frozen_startup()
    try:
        assert "PUBLIC_APP_ORIGIN" not in run_backend.os.environ
        assert "ALLOWED_ORIGINS" not in run_backend.os.environ
        # Other computers on the network reach the server through this address.
        assert run_backend.os.environ["BIND_HOST"] == "0.0.0.0"
    finally:
        lock.__exit__(None, None, None)


def test_backend_started_frontend_listens_on_every_interface(tmp_path: Path, monkeypatch):
    captured: dict = {}

    class FakeProcess:
        stdout = BytesIO()

    def fake_popen(args, **kwargs):
        captured.update(kwargs["env"])
        return FakeProcess()

    monkeypatch.setattr(
        run_backend, "packaged_frontend", lambda: (tmp_path / "node", tmp_path / "server.js")
    )
    monkeypatch.setattr(run_backend, "Popen", fake_popen)
    monkeypatch.setattr(run_backend, "DATA_DIR", tmp_path)
    monkeypatch.setattr(run_backend, "open_frontend_when_ready", lambda _: None, raising=False)

    run_backend.start_frontend()

    assert captured["HOSTNAME"] == "0.0.0.0"


def test_frozen_startup_does_not_migrate_legacy_data(monkeypatch):
    legacy_calls = []
    schema_migrations = []
    monkeypatch.setattr(run_backend.sys, "frozen", True, raising=False)
    monkeypatch.setattr(run_backend, "configure_logging", lambda *_: None)
    monkeypatch.setattr(run_backend, "maintenance_command", lambda: False)
    monkeypatch.setattr(run_backend, "run_migrations", lambda: schema_migrations.append(True))
    monkeypatch.setattr(run_backend, "start_frontend", lambda: None)
    monkeypatch.setattr(run_backend.uvicorn, "run", lambda *args, **kwargs: None)
    monkeypatch.setattr(run_backend, "stop_frontend", lambda _: None)
    monkeypatch.setattr(
        run_backend,
        "migrate_legacy_data",
        lambda *args: legacy_calls.append(args),
        raising=False,
    )

    run_backend.start_runtime()

    assert legacy_calls == []
    assert schema_migrations == [True]


def test_package_server_limits_open_connections(monkeypatch):
    server_kwargs: list[dict] = []
    monkeypatch.setattr(run_backend, "configure_logging", lambda *_: None)
    monkeypatch.setattr(run_backend, "maintenance_command", lambda: False)
    monkeypatch.setattr(run_backend, "run_migrations", lambda: None)
    monkeypatch.setattr(run_backend, "start_frontend", lambda: None)
    monkeypatch.setattr(run_backend.uvicorn, "run", lambda *_, **kw: server_kwargs.append(kw))
    monkeypatch.setattr(run_backend, "stop_frontend", lambda _: None)

    run_backend.start_runtime()

    assert [kw["limit_concurrency"] for kw in server_kwargs] == [200]


@pytest.mark.usefixtures("root_logging")
def test_package_log_uses_shared_format(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(run_backend, "_LOG_PATH", None)

    path = run_backend.configure_logging(tmp_path, "DEBUG")

    assert path == tmp_path / "logs" / "sims-backend.log"
    root = logging.getLogger()
    file_handler = next(h for h in root.handlers if isinstance(h, RotatingFileHandler))
    assert isinstance(file_handler.formatter, IsoTimeFormatter)
    assert root.level == logging.DEBUG


@pytest.mark.usefixtures("root_logging")
def test_package_log_level_applies_after_early_setup(tmp_path: Path, monkeypatch):
    # The frozen start-up sets logging up before settings load; the later call
    # with LOG_LEVEL reaches the early return and must still apply the level.
    monkeypatch.setattr(run_backend, "_LOG_PATH", None)
    run_backend.configure_logging(tmp_path)

    run_backend.configure_logging(tmp_path, "WARNING")

    assert logging.getLogger().level == logging.WARNING


def test_frozen_start_logs_invalid_setting(tmp_path: Path):
    backend_dir = Path(run_backend.__file__).resolve().parent
    result = subprocess.run(
        [sys.executable, "-c", "import sys; sys.frozen = True; import run_backend"],
        cwd=backend_dir,
        env={**os.environ, "SIMS_DATA_DIR": str(tmp_path), "LOG_LEVEL": "verbose"},
        capture_output=True,
        timeout=60,
        check=False,
    )

    stderr = result.stderr.decode("utf-8")
    assert result.returncode == 1
    assert "Traceback" not in stderr
    assert "input_value" not in stderr
    log = (tmp_path / "logs" / "sims-backend.log").read_text(encoding="utf-8")
    assert "SIMS cannot start because a setting is not valid" in log
    assert "LOG_LEVEL" in log
    assert "input_value" not in log
    assert "backend\\sims-config.env" in log
    assert (
        "If a Windows environment variable has the same name as the setting, change or remove it"
        in log
    )
    assert "If you only comment out the line" in log


def run_with_held_lock(tmp_path: Path, args: list[str]) -> tuple[subprocess.CompletedProcess, str]:
    backend_dir = Path(run_backend.__file__).resolve().parent
    with instance_lock(tmp_path):
        result = subprocess.run(
            args,
            cwd=backend_dir,
            env={**os.environ, "SIMS_DATA_DIR": str(tmp_path)},
            capture_output=True,
            timeout=60,
            check=False,
        )
    log = (tmp_path / "logs" / "sims-backend.log").read_text(encoding="utf-8")
    return result, log


def test_frozen_preparation_failure_reaches_the_bootloader(tmp_path: Path):
    result, log = run_with_held_lock(
        tmp_path, [sys.executable, "-c", "import sys; sys.frozen = True; import run_backend"]
    )

    stderr = result.stderr.decode("utf-8")
    assert result.returncode == 1
    assert "Frozen startup preparation failed" in log
    assert "another SIMS instance" in log
    # One copy comes from the log stream and one from the unhandled exception that
    # the Windows bootloader shows in its dialog.
    assert stderr.count("RuntimeError: another SIMS instance") == 2


def test_startup_failure_reaches_the_bootloader(tmp_path: Path):
    result, log = run_with_held_lock(tmp_path, [sys.executable, "run_backend.py"])

    stderr = result.stderr.decode("utf-8")
    assert result.returncode == 1
    assert "SIMS startup failed" in log
    assert "another SIMS instance" in log
    assert stderr.count("RuntimeError: another SIMS instance") == 2
