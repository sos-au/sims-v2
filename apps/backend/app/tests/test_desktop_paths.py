from pathlib import Path

import pytest

from app.core.paths import resolve_data_dir

pytestmark = pytest.mark.runtime


def test_source_data_dir_stays_inside_backend(tmp_path: Path):
    assert (
        resolve_data_dir(
            app_dir=tmp_path,
            environ={},
            frozen=False,
            platform="darwin",
            home=tmp_path / "home",
        )
        == tmp_path / ".local"
    )


def test_frozen_windows_data_dir_uses_local_app_data(tmp_path: Path):
    assert (
        resolve_data_dir(
            app_dir=tmp_path,
            environ={"LOCALAPPDATA": str(tmp_path / "local")},
            frozen=True,
            platform="win32",
            home=tmp_path / "home",
        )
        == tmp_path / "local" / "SIMS"
    )


def test_frozen_macos_data_dir_uses_application_support(tmp_path: Path):
    assert (
        resolve_data_dir(
            app_dir=tmp_path,
            environ={},
            frozen=True,
            platform="darwin",
            home=tmp_path / "home",
        )
        == tmp_path / "home" / "Library" / "Application Support" / "SIMS"
    )


def test_relative_override_is_rejected(tmp_path: Path):
    with pytest.raises(ValueError, match="absolute path"):
        resolve_data_dir(
            app_dir=tmp_path,
            environ={"SIMS_DATA_DIR": "relative-data"},
            frozen=True,
            platform="win32",
            home=tmp_path / "home",
        )
