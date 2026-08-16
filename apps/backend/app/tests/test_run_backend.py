from pathlib import Path

import pytest

from run_backend import instance_lock

pytestmark = pytest.mark.runtime


def test_instance_lock_rejects_second_runtime(tmp_path: Path):
    with instance_lock(tmp_path):
        with pytest.raises(RuntimeError, match="another SIMS instance"):
            with instance_lock(tmp_path):
                pass
