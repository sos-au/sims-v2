"""Application settings loaded from environment variables via pydantic-settings."""

import re
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import Field, PrivateAttr, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.paths import ENV_FILES, FROZEN, LOCAL_DIR, MEDIA_DIR

# ---------------------------------------------------------------------------
# Tour EOI integration — fixed behaviour (module constants, NOT settings).
# SIMS pulls configured locations' verified tour expressions of interest from
# the tour-eoi service; only the URL, key, location-to-centre map, on/off switch
# and interval are configurable (see Settings.TOUR_EOI_*).
# ---------------------------------------------------------------------------

HTTP_TIMEOUT_SECONDS = 15
RUN_DEADLINE_SECONDS = 120
MANUAL_COOLDOWN_SECONDS = 60
REMOVAL_GUARD_FRACTION = 0.2
BACKOFF_BASE_MINUTES = 30
TOUR_EOI_INTERVAL_MIN_MINUTES = 15
TOUR_EOI_INTERVAL_MAX_MINUTES = 1440
TOUR_EOI_DEFAULT_INTERVAL_MINUTES = 180

# tour-eoi documents teoi_ + token_urlsafe(32) (43 chars), but it accepts any token whose
# SHA-256 it holds, so also allow other generators (e.g. 64 hex chars from openssl).
_TOUR_EOI_KEY_RE = re.compile(r"teoi_[A-Za-z0-9_-]{32,128}")
# tour-eoi location slugs ("melbourne").
_TOUR_EOI_LOCATION_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
_TOUR_EOI_CENTRE_CODE_RE = re.compile(r"[A-Z0-9][A-Z0-9-]{0,9}")
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_TRUE_VALUES = frozenset({"1", "true", "yes"})


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=tuple(str(path) for path in ENV_FILES),
        extra="ignore",
    )
    # Database
    DB_URL: str = f"sqlite:///{(LOCAL_DIR / ('sims.db' if FROZEN else 'sims-dev.db')).as_posix()}"

    # App. Default to production so an unset env var never enables dev-only behaviour.
    APP_ENV: str = "production"
    ALLOWED_ORIGINS: str = ""
    PUBLIC_APP_ORIGIN: str = "http://localhost:3000"
    TRUSTED_PROXY_IPS: str = ""
    SESSION_COOKIE_DOMAIN: str = ""
    BIND_HOST: str = "127.0.0.1"
    BIND_PORT: int = 8000
    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    # Temporarily disabled pending review of offline Badgy package handling.
    BADGY_PACKAGE_PASSWORD_ENABLED: bool = False

    @model_validator(mode="after")
    def validate_production_settings(self) -> "Settings":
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
            raise ValueError("PUBLIC_APP_ORIGIN must be a valid absolute origin") from exc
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
        if self.APP_ENV == "production" and public_origin.scheme != "https":
            raise ValueError("PUBLIC_APP_ORIGIN must use HTTPS in production")
        if FROZEN and self.DB_URL.startswith("sqlite:///"):
            database = self.DB_URL.removeprefix("sqlite:///").split("?", 1)[0]
            if not Path(database).expanduser().is_absolute():
                raise ValueError("DB_URL must use an absolute SQLite path in a packaged app")
        if FROZEN:
            if not Path(self.STORAGE_LOCAL_ROOT).expanduser().is_absolute():
                raise ValueError("STORAGE_LOCAL_ROOT must use an absolute path in a packaged app")
        return self

    # Bootstrap: comma-separated usernames eligible for one-time founding admin
    # promotion during controlled local provisioning.
    BOOTSTRAP_ADMIN_USERNAMES: str = ""

    # File storage — backend-agnostic blob store (sangat photos, documents).
    # STORAGE_BACKEND: local (disk, for laptop deployments) | azure | s3.
    STORAGE_BACKEND: str = "local"
    STORAGE_LOCAL_ROOT: str = str(MEDIA_DIR)  # used when STORAGE_BACKEND=local
    MAX_UPLOAD_MB: int = 25  # hard cap on any single upload
    AZURE_STORAGE_CONNECTION_STRING: str = ""  # used when STORAGE_BACKEND=azure
    AZURE_STORAGE_CONTAINER: str = "sims-files"

    # Deletion safety window for attendance recorded against physical cards.
    CARD_ATTENDANCE_WINDOW_DAYS: int = 90

    # Optional deployment-managed secret for encrypting recoverable phone-tree
    # workbook passwords. Local installs generate a private key in the SIMS data
    # directory when this is unset.
    PHONE_TREE_ENCRYPTION_KEY: str = Field(default="", repr=False)

    # Compose provisions SECRET_KEY outside the database; keep it separate
    # from the feed bearer token. Desktop installs use a private local key.
    EOI_WRAPPING_SECRET: SecretStr = Field(
        default=SecretStr(""), validation_alias="SECRET_KEY", repr=False, exclude=True
    )

    # Tour EOI integration (Decision 038). Read through the safe-conversion
    # properties below, so a malformed value disables the feature instead of
    # crashing startup. The key is a bearer token ("teoi_" + 32-128 urlsafe
    # chars) — never log it or put it in a URL.
    TOUR_EOI_API_URL: str = ""
    TOUR_EOI_API_KEY: str = Field(default="", repr=False)
    # Comma-separated ``location:CENTRE`` pairs. When empty, the legacy single
    # location/code settings below remain authoritative.
    TOUR_EOI_LOCATION_CENTRES: str = ""
    TOUR_EOI_INCLUDE_GUESTS: bool = False
    TOUR_EOI_LOCATION: str = "melbourne"
    TOUR_EOI_CENTRE_CODE: str = "MEL"
    TOUR_EOI_SYNC_ENABLED: bool = False
    TOUR_EOI_INTERVAL_MINUTES: int = TOUR_EOI_DEFAULT_INTERVAL_MINUTES
    _saved_scope_legacy: bool | None = PrivateAttr(default=None)

    @property
    def tour_eoi_scope_legacy(self) -> bool:
        """Explicit multi-location mode confines legacy ID lookups to the source centre."""
        if self._saved_scope_legacy is not None:
            return self._saved_scope_legacy
        return bool(self.TOUR_EOI_LOCATION_CENTRES.strip())

    @field_validator("LOG_LEVEL", mode="before")
    @classmethod
    def _log_level(cls, value: Any) -> Any:
        return value.strip().upper() if isinstance(value, str) else value

    @field_validator("TOUR_EOI_SYNC_ENABLED", "TOUR_EOI_INCLUDE_GUESTS", mode="before")
    @classmethod
    def _tour_eoi_sync_enabled(cls, value: Any) -> bool:
        if isinstance(value, bool):
            return value
        return str(value or "").strip().lower() in _TRUE_VALUES

    @field_validator("TOUR_EOI_INTERVAL_MINUTES", mode="before")
    @classmethod
    def _tour_eoi_interval(cls, value: Any) -> int:
        if isinstance(value, bool):
            return TOUR_EOI_DEFAULT_INTERVAL_MINUTES
        if isinstance(value, int):
            return value
        try:
            return int(str(value).strip())
        except TypeError, ValueError:
            return TOUR_EOI_DEFAULT_INTERVAL_MINUTES

    @property
    def tour_eoi_api_key(self) -> str:
        """The stripped key when well-formed, else "" (treated as unconfigured)."""
        key = (self.TOUR_EOI_API_KEY or "").strip()
        return key if _TOUR_EOI_KEY_RE.fullmatch(key) else ""

    @property
    def tour_eoi_api_url(self) -> str:
        """Base URL without a trailing slash, else "".

        https is required; plain http is accepted only for a localhost tour-eoi
        while APP_ENV is "development" (fail closed, like other dev-only paths).
        """
        url = (self.TOUR_EOI_API_URL or "").strip().rstrip("/")
        try:
            parts = urlsplit(url)
            hostname = parts.hostname
            _ = parts.port  # raises ValueError for an invalid port
        except ValueError:
            return ""
        if not hostname or parts.query or parts.fragment or parts.username or parts.password:
            return ""
        if parts.scheme == "https":
            return url
        if parts.scheme == "http" and self.APP_ENV == "development" and hostname in _LOCAL_HOSTS:
            return url
        return ""

    @property
    def tour_eoi_location(self) -> str:
        """The tour-eoi location slug, else "" (treated as unconfigured)."""
        location = (self.TOUR_EOI_LOCATION or "").strip().lower()
        return location if _TOUR_EOI_LOCATION_RE.fullmatch(location) else ""

    @property
    def tour_eoi_centre_code(self) -> str:
        """Code of the SIMS centre the mirrored submissions belong to."""
        return (self.TOUR_EOI_CENTRE_CODE or "").strip().upper()

    @property
    def tour_eoi_location_centres(self) -> tuple[tuple[str, str], ...]:
        """Validated ``(tour-eoi location, SIMS centre code)`` pairs.

        The multi-location setting is fail-closed: one malformed or duplicate
        pair disables the integration instead of silently syncing only part of
        the configured national snapshot. An empty setting preserves the
        original ``TOUR_EOI_LOCATION`` / ``TOUR_EOI_CENTRE_CODE`` behaviour.
        """
        raw = (self.TOUR_EOI_LOCATION_CENTRES or "").strip()
        if not raw:
            location = self.tour_eoi_location
            centre_code = self.tour_eoi_centre_code
            if not location or not _TOUR_EOI_CENTRE_CODE_RE.fullmatch(centre_code):
                return ()
            return ((location, centre_code),)

        pairs: list[tuple[str, str]] = []
        locations: set[str] = set()
        for entry in raw.split(","):
            parts = entry.strip().split(":")
            if len(parts) != 2:
                return ()
            location = parts[0].strip().lower()
            centre_code = parts[1].strip().upper()
            if (
                not _TOUR_EOI_LOCATION_RE.fullmatch(location)
                or not _TOUR_EOI_CENTRE_CODE_RE.fullmatch(centre_code)
                or location in locations
            ):
                return ()
            locations.add(location)
            pairs.append((location, centre_code))
        return tuple(pairs)

    @property
    def tour_eoi_configured(self) -> bool:
        return bool(
            self.tour_eoi_api_url and self.tour_eoi_api_key and self.tour_eoi_location_centres
        )

    @property
    def tour_eoi_sync_enabled(self) -> bool:
        return bool(self.TOUR_EOI_SYNC_ENABLED)

    @property
    def tour_eoi_interval_minutes(self) -> int:
        try:
            minutes = int(self.TOUR_EOI_INTERVAL_MINUTES)
        except TypeError, ValueError:
            return TOUR_EOI_DEFAULT_INTERVAL_MINUTES
        return max(TOUR_EOI_INTERVAL_MIN_MINUTES, min(TOUR_EOI_INTERVAL_MAX_MINUTES, minutes))

    @property
    def allowed_origins_list(self) -> list[str]:
        origins = [o.strip() for o in self.ALLOWED_ORIGINS.split(",") if o.strip()]
        if not origins and FROZEN:
            # A single-PC package serves its pages from here; a server names
            # its HTTPS origin in sims-config.env instead.
            return ["http://localhost:3000"]
        return origins

    @property
    def session_cookie_secure(self) -> bool:
        origins = self.allowed_origins_list
        if self.APP_ENV == "production":
            return True
        return bool(origins) and all(origin.startswith("https://") for origin in origins)

    @property
    def local_storage_root(self) -> Path:
        if self.STORAGE_BACKEND.strip().lower() != "local":
            raise RuntimeError("desktop backup requires local file storage")
        return Path(self.STORAGE_LOCAL_ROOT).expanduser()

    def is_allowed_origin(self, origin: str) -> bool:
        if origin in self.allowed_origins_list:
            return True
        if FROZEN or self.APP_ENV not in {"development", "test"}:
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
