"""Application settings loaded from environment variables via pydantic-settings."""

from pathlib import Path
import sys
from urllib.parse import urlsplit

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _has_repeated_block(value: str) -> bool:
    for block_length in range(1, len(value) // 2 + 1):
        if len(value) % block_length == 0:
            repetitions = len(value) // block_length
            if value == value[:block_length] * repetitions:
                return True
    return False


# Determine the application directory.
#
# Development:
#   <project>/apps/backend/
#
# PyInstaller:
#   <installation folder>/backend.exe
#
# In both cases, application data such as .env, .local and uploads
# are kept outside the PyInstaller temporary extraction directory.
if getattr(sys, "frozen", False):
    APP_DIR = Path(sys.executable).resolve().parent
else:
    APP_DIR = Path(__file__).resolve().parents[2]

ENV_FILE = APP_DIR / ".env"
LOCAL_DIR = APP_DIR / ".local"
UPLOADS_DIR = APP_DIR / "uploads"


class Settings(BaseSettings):
    # model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        extra="ignore",
    )
    # Database
    # DB_URL: str = "sqlite:///./.local/sims-dev.db"
    DB_URL: str = f"sqlite:///{(LOCAL_DIR / 'sims-dev.db').as_posix()}"

    # App. Default to production so an unset env var never enables dev-only behaviour.
    APP_ENV: str = "production"
    SECRET_KEY: str = "change-me"
    ALLOWED_ORIGINS: str = ""
    PUBLIC_APP_ORIGIN: str = "http://localhost:3000"
    TRUSTED_PROXY_IPS: str = ""
    SESSION_COOKIE_DOMAIN: str = ""
    # Temporarily disabled pending review of offline Badgy package handling.
    BADGY_PACKAGE_PASSWORD_ENABLED: bool = False

    @model_validator(mode="after")
    def validate_production_secret(self) -> "Settings":
        self.APP_ENV = self.APP_ENV.strip().lower()
        if self.APP_ENV in {"prod", "staging"}:
            self.APP_ENV = "production"
        elif self.APP_ENV not in {"production", "development", "test"}:
            self.APP_ENV = "production"
        self.PUBLIC_APP_ORIGIN = self.PUBLIC_APP_ORIGIN.strip().rstrip("/")
        try:
            public_origin = urlsplit(self.PUBLIC_APP_ORIGIN)
            hostname = public_origin.hostname
            port = public_origin.port
        except ValueError as exc:
            raise ValueError(
                "PUBLIC_APP_ORIGIN must be a valid absolute origin"
            ) from exc
        if (
            not public_origin.scheme
            or not public_origin.netloc
            or not hostname
            or (port is not None and not 1 <= port <= 65535)
            or public_origin.path
            or public_origin.query
            or public_origin.fragment
        ):
            raise ValueError("PUBLIC_APP_ORIGIN must be a valid absolute origin")
        secret = self.SECRET_KEY.strip()
        production_environment = self.APP_ENV == "production"
        if production_environment and (
            secret != self.SECRET_KEY
            or len(secret) < 32
            or len(set(secret)) < 16
            or _has_repeated_block(secret)
            or secret in {"", "change-me", "test-only"}
        ):
            raise ValueError(
                "SECRET_KEY must be a unique 32-character production secret"
            )
        if production_environment and public_origin.scheme != "https":
            raise ValueError("PUBLIC_APP_ORIGIN must use HTTPS in production")
        return self

    # Bootstrap: comma-separated usernames eligible for one-time founding admin
    # promotion during controlled local provisioning.
    BOOTSTRAP_ADMIN_USERNAMES: str = ""

    # File storage — backend-agnostic blob store (sangat photos, documents).
    # STORAGE_BACKEND: local (disk, for laptop deployments) | azure | s3.
    STORAGE_BACKEND: str = "local"
    # STORAGE_LOCAL_ROOT: str = "./uploads"  # used when STORAGE_BACKEND=local
    STORAGE_LOCAL_ROOT: str = str(UPLOADS_DIR)
    MAX_UPLOAD_MB: int = 25  # hard cap on any single upload
    AZURE_STORAGE_CONNECTION_STRING: str = ""  # used when STORAGE_BACKEND=azure
    AZURE_STORAGE_CONTAINER: str = "sims-files"

    @property
    def allowed_origins_list(self) -> list[str]:
        return [o.strip() for o in self.ALLOWED_ORIGINS.split(",") if o.strip()]

    def is_allowed_origin(self, origin: str) -> bool:
        if origin in self.allowed_origins_list:
            return True
        if self.APP_ENV not in {"development", "test"}:
            return False
        try:
            parsed = urlsplit(origin)
            port = parsed.port
            hostname = parsed.hostname
        except ValueError:
            return False
        return (
            parsed.scheme == "http"
            and hostname == "localhost"
            and port is not None
            and 1 <= port <= 65535
            and not parsed.path
            and not parsed.query
            and not parsed.fragment
        )

    @property
    def bootstrap_admin_usernames_list(self) -> list[str]:
        return [
            username.strip().casefold()
            for username in self.BOOTSTRAP_ADMIN_USERNAMES.split(",")
            if username.strip()
        ]

    @property
    def trusted_proxy_ips(self) -> set[str]:
        return {
            value.strip()
            for value in self.TRUSTED_PROXY_IPS.split(",")
            if value.strip()
        }


settings = Settings()

# Make sure application data directories exist.
LOCAL_DIR.mkdir(parents=True, exist_ok=True)
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)

print("=" * 60)
print("SIMS STARTUP DIAGNOSTICS")
print("=" * 60)
print("Running frozen       :", getattr(sys, "frozen", False))
print("Executable           :", sys.executable)
print("Application Directory:", APP_DIR)
print("Environment File     :", ENV_FILE)
print("Environment Exists  :", ENV_FILE.exists())
print("APP_ENV              :", settings.APP_ENV)
print("Database URL         :", settings.DB_URL)
print("Database Exists      :", (LOCAL_DIR / "sims.db").exists())
print("Database Directory   :", LOCAL_DIR)
print("Uploads Directory    :", UPLOADS_DIR)
print("Uploads Exists       :", UPLOADS_DIR.exists())
print("=" * 60)
