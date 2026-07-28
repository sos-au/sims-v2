"""Application settings loaded from environment variables via pydantic-settings."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Database
    DB_URL: str = "sqlite:///./.local/sims.db"

    # App. Default to production so an UNSET env var never silently enables the
    # dev auth-bypass (which resolves to a national superuser). Local dev sets
    # APP_ENV=development explicitly in .env.
    APP_ENV: str = "production"
    SECRET_KEY: str = "change-me"
    ALLOWED_ORIGINS: str = "http://localhost:3000,http://localhost:5173"
    SESSION_COOKIE_DOMAIN: str = ""

    # Bootstrap: comma-separated emails eligible for one-time founding admin
    # promotion during controlled local provisioning.
    BOOTSTRAP_ADMIN_EMAILS: str = ""

    # File storage — backend-agnostic blob store (member photos, documents).
    # STORAGE_BACKEND: local (disk, for laptop deployments) | azure | s3.
    STORAGE_BACKEND: str = "local"
    STORAGE_LOCAL_ROOT: str = "./uploads"  # used when STORAGE_BACKEND=local
    MAX_UPLOAD_MB: int = 25  # hard cap on any single upload
    AZURE_STORAGE_CONNECTION_STRING: str = ""  # used when STORAGE_BACKEND=azure
    AZURE_STORAGE_CONTAINER: str = "sims-files"

    @property
    def allowed_origins_list(self) -> list[str]:
        return [o.strip() for o in self.ALLOWED_ORIGINS.split(",") if o.strip()]

    @property
    def bootstrap_admin_emails_list(self) -> list[str]:
        return [e.strip().lower() for e in self.BOOTSTRAP_ADMIN_EMAILS.split(",") if e.strip()]


settings = Settings()
