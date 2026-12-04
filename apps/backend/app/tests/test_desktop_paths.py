from pathlib import Path

import pytest
from pydantic_settings import SettingsConfigDict

from app.core.config import Settings
from app.core.paths import resolve_data_dir, resolve_env_files

pytestmark = pytest.mark.runtime


def _settings_from(*files: Path) -> Settings:
    class FileSettings(Settings):
        model_config = SettingsConfigDict(env_file=tuple(str(f) for f in files), extra="ignore")

    return FileSettings()


def test_frozen_runtime_reads_state_config_then_local_env(tmp_path: Path):
    assert resolve_env_files(app_dir=tmp_path / "app", data_dir=tmp_path / "data", frozen=True) == (
        tmp_path / "data" / "sims-config.env",
        tmp_path / "data" / ".env",
    )


def test_source_runtime_reads_only_backend_env(tmp_path: Path):
    assert resolve_env_files(app_dir=tmp_path, data_dir=tmp_path / ".local", frozen=False) == (
        tmp_path / ".env",
    )


def test_state_config_sets_card_origin_and_local_env_overrides_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.delenv("PUBLIC_APP_ORIGIN", raising=False)
    state_config = tmp_path / "sims-config.env"
    local_env = tmp_path / ".env"
    state_config.write_text("PUBLIC_APP_ORIGIN=https://vic.sims.example.org/\n")

    assert (
        _settings_from(state_config, local_env).PUBLIC_APP_ORIGIN == "https://vic.sims.example.org"
    )

    local_env.write_text("PUBLIC_APP_ORIGIN=https://override.sims.example.org\n")
    assert (
        _settings_from(state_config, local_env).PUBLIC_APP_ORIGIN
        == "https://override.sims.example.org"
    )


def test_missing_config_files_keep_localhost_card_origin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.delenv("PUBLIC_APP_ORIGIN", raising=False)
    files = (tmp_path / "sims-config.env", tmp_path / ".env")
    assert _settings_from(*files).PUBLIC_APP_ORIGIN == "http://localhost:3000"


def test_state_config_rejects_origin_with_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("PUBLIC_APP_ORIGIN", raising=False)
    state_config = tmp_path / "sims-config.env"
    state_config.write_text("PUBLIC_APP_ORIGIN=https://vic.sims.example.org/check-in\n")
    with pytest.raises(ValueError, match="PUBLIC_APP_ORIGIN"):
        _settings_from(state_config)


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


def test_packaged_runtime_accepts_only_local_page_origin_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import app.core.config as config

    monkeypatch.delenv("ALLOWED_ORIGINS", raising=False)
    monkeypatch.setattr(config, "FROZEN", True)
    monkeypatch.setenv("DB_URL", f"sqlite:///{(tmp_path / 'sims.db').as_posix()}")
    settings = _settings_from(tmp_path / "sims-config.env")

    assert settings.is_allowed_origin("http://localhost:3000")
    assert not settings.is_allowed_origin("https://sims-mel.sosau.org")


def test_state_config_allows_server_origin_and_drops_local_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import app.core.config as config

    monkeypatch.delenv("ALLOWED_ORIGINS", raising=False)
    monkeypatch.setattr(config, "FROZEN", True)
    monkeypatch.setenv("DB_URL", f"sqlite:///{(tmp_path / 'sims.db').as_posix()}")
    state_config = tmp_path / "sims-config.env"
    state_config.write_text("ALLOWED_ORIGINS=https://sims-mel.sosau.org\n")
    settings = _settings_from(state_config)

    assert settings.is_allowed_origin("https://sims-mel.sosau.org")
    assert not settings.is_allowed_origin("http://localhost:3000")


@pytest.mark.parametrize(
    ("app_env", "allowed_origins", "secure"),
    [
        ("production", "", True),
        ("development", "https://sims-mel.sosau.org", True),
        ("development", "https://a.example.org,https://b.example.org", True),
        ("development", "https://sims-mel.sosau.org,http://localhost:3000", False),
        ("development", "http://localhost:3000", False),
        ("development", "", False),
    ],
)
def test_session_cookie_is_secure_when_every_page_origin_is_https(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    app_env: str,
    allowed_origins: str,
    secure: bool,
):
    monkeypatch.delenv("ALLOWED_ORIGINS", raising=False)
    monkeypatch.setenv("APP_ENV", app_env)
    if app_env == "production":
        monkeypatch.setenv("PUBLIC_APP_ORIGIN", "https://sims-mel.sosau.org")
        monkeypatch.setenv("SECRET_KEY", "x" * 64)
    state_config = tmp_path / "sims-config.env"
    state_config.write_text(f"ALLOWED_ORIGINS={allowed_origins}\n")

    assert _settings_from(state_config).session_cookie_secure is secure
