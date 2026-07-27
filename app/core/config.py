"""Application settings loaded from environment variables via pydantic-settings."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Database
    DB_URL: str = "sqlite:///./.local/sims.db"

    # Clerk
    CLERK_SECRET_KEY: str = ""
    # Backend API JWKS requires CLERK_SECRET_KEY. Prefer your Frontend API
    # URL + /.well-known/jwks.json for a public, unauthenticated endpoint.
    CLERK_JWKS_URL: str = "https://api.clerk.com/v1/jwks"
    # Svix signing secret for the Clerk webhook (POST /users/sync). Format
    # "whsec_<base64>". When unset, the webhook is only accepted in development.
    CLERK_WEBHOOK_SECRET: str = ""

    # App. Default to production so an UNSET env var never silently enables the
    # dev auth-bypass (which resolves to a national superuser). Local dev sets
    # APP_ENV=development explicitly in .env.
    APP_ENV: str = "production"
    SECRET_KEY: str = "change-me"
    ALLOWED_ORIGINS: str = "http://localhost:3000,http://localhost:5173"

    # Bootstrap: comma-separated emails auto-granted NATIONAL_ADMIN on first
    # /users/sync when they have no roles yet (solves the first-admin chicken-
    # and-egg). Unset once the founding admin is in place.
    BOOTSTRAP_ADMIN_EMAILS: str = ""

    # Onboarding shortcut: when true, an authenticated Clerk user with no User
    # row is auto-created and granted NATIONAL_ADMIN on first sign-in. PERMISSIVE
    # — anyone who can sign up to the Clerk instance becomes a national admin, so
    # keep Clerk sign-ups restricted while this is on. Turn off once seeded.
    AUTO_PROVISION_ADMIN: bool = False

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
