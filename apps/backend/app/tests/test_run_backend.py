from io import BytesIO
from pathlib import Path

import pytest

from run_backend import MAX_FRONTEND_LOG_BYTES, instance_lock, relay_frontend_log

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
