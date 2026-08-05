"""Application settings loaded from environment variables via pydantic-settings."""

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


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Database
    DB_URL: str = "sqlite:///./.local/sims-dev.db"

    # App. Default to production so an unset env var never enables dev-only behaviour.
    APP_ENV: str = "production"
    SECRET_KEY: str = "change-me"
    ALLOWED_ORIGINS: str = ""
    TRUSTED_PROXY_IPS: str = ""
    SESSION_COOKIE_DOMAIN: str = ""

    @model_validator(mode="after")
    def validate_production_secret(self) -> "Settings":
        self.APP_ENV = self.APP_ENV.strip().lower()
        if self.APP_ENV in {"prod", "staging"}:
            self.APP_ENV = "production"
        elif self.APP_ENV not in {"production", "development", "test"}:
            self.APP_ENV = "production"
        secret = self.SECRET_KEY.strip()
        production_environment = self.APP_ENV == "production"
        if production_environment and (
            secret != self.SECRET_KEY
            or len(secret) < 32
            or len(set(secret)) < 16
            or _has_repeated_block(secret)
            or secret in {"", "change-me", "test-only"}
        ):
            raise ValueError("SECRET_KEY must be a unique 32-character production secret")
        return self

    # Bootstrap: comma-separated usernames eligible for one-time founding admin
    # promotion during controlled local provisioning.
    BOOTSTRAP_ADMIN_USERNAMES: str = ""

    # File storage — backend-agnostic blob store (sangat photos, documents).
    # STORAGE_BACKEND: local (disk, for laptop deployments) | azure | s3.
    STORAGE_BACKEND: str = "local"
    STORAGE_LOCAL_ROOT: str = "./uploads"  # used when STORAGE_BACKEND=local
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
        return {value.strip() for value in self.TRUSTED_PROXY_IPS.split(",") if value.strip()}


settings = Settings()
