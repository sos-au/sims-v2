"""One authoritative Tour EOI configuration for web requests and scheduled runs."""

import re
from typing import Literal
from urllib.parse import urlsplit

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from app.core.config import Settings, settings
from app.models.centre import Centre
from app.models.tour_eoi_settings import (
    TourEoiFeedSettings,
    TourEoiLocationMapping,
    TourEoiSettingsRead,
    TourEoiSettingsWrite,
)
from app.services import audit_service, tour_eoi_credentials

CANONICAL_ORIGIN = "https://tour-eoi.azurewebsites.net"
_LOCAL = {"localhost", "127.0.0.1", "::1"}


class InvalidFeedSettings(ValueError):
    pass


class FeedSettingsConflict(Exception):
    pass


def _endpoint(value: str) -> tuple[str, str]:
    """Parse an unambiguous origin plus optional *simple* operator-configured path."""
    url = value.strip()
    if not url or not url.isascii() or re.search(r"[\s\x00-\x1f\x7f\\?#@%]", url):
        return "", ""
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
    except ValueError:
        return "", ""
    if not host or parts.netloc.endswith(":") or port == 0:
        return "", ""
    if not (re.fullmatch(r"[A-Za-z0-9.-]+", host) or host == "::1"):
        return "", ""
    if parts.scheme != "https" and not (
        settings.APP_ENV == "development" and parts.scheme == "http" and host in _LOCAL
    ):
        return "", ""
    if host in _LOCAL and settings.APP_ENV != "development":
        return "", ""
    # Don't treat attacker-controlled paths as deployment-approved destinations.
    path = parts.path.removesuffix("/")
    if path and not re.fullmatch(r"(?:/[A-Za-z0-9_-]+)+", path):
        return "", ""
    host = f"[{host}]" if host == "::1" else host
    default_port = 443 if parts.scheme == "https" else 80
    authority = host if port in (None, default_port) else f"{host}:{port}"
    origin = f"{parts.scheme}://{authority}"
    return origin, origin + path


def _trusted_endpoint(value: str) -> str:
    origin, endpoint = _endpoint(value)
    operator_origin, operator_endpoint = _endpoint(settings.TOUR_EOI_API_URL)
    if origin and (
        endpoint == CANONICAL_ORIGIN
        or (origin == operator_origin and endpoint in {operator_origin, operator_endpoint})
    ):
        return endpoint
    return ""


def _snapshot(db: Session, row: TourEoiFeedSettings | None) -> Settings:
    if row is None:
        return settings.model_copy()
    endpoint = _endpoint(row.api_url)[1]
    key = (
        tour_eoi_credentials.recover(db, endpoint, row.encrypted_key)
        if endpoint and row.encrypted_key
        else ""
    )
    # Keep TOUR_EOI_LOCATION / CENTRE_CODE: they designate the owner of old,
    # untagged mirror rows, NOT the administrator's newly chosen first source.
    snapshot = settings.model_copy(
        update={
            "TOUR_EOI_API_URL": endpoint,
            "TOUR_EOI_API_KEY": key,
            # An invalid stored map must never fall back to the legacy source.
            "TOUR_EOI_LOCATION_CENTRES": row.location_centres.strip() or ":",
            "TOUR_EOI_LOCATION": row.legacy_location,
            "TOUR_EOI_CENTRE_CODE": row.legacy_centre_code,
            "TOUR_EOI_INCLUDE_GUESTS": row.include_guests,
            "TOUR_EOI_SYNC_ENABLED": row.sync_enabled,
            "TOUR_EOI_INTERVAL_MINUTES": row.interval_minutes,
        }
    )
    snapshot._saved_scope_legacy = row.scope_legacy
    return snapshot


def effective_settings(db: Session) -> Settings:
    """Resolve once per operation, without mutating or caching deployment settings."""
    return _snapshot(db, db.get(TourEoiFeedSettings, 1))


def location_mapping_settings(db: Session) -> Settings:
    """Read just the routing map; role administration does not need a feed credential."""
    mapping = db.exec(select(TourEoiFeedSettings.location_centres)).one_or_none()
    if mapping is None:
        return settings
    return settings.model_copy(update={"TOUR_EOI_LOCATION_CENTRES": mapping.strip() or ":"})


def _read(
    config: Settings, source: Literal["database", "deployment"], *, has_api_key: bool, revision: int
) -> TourEoiSettingsRead:
    return TourEoiSettingsRead(
        revision=revision,
        api_url=_endpoint(config.tour_eoi_api_url)[1],
        has_api_key=has_api_key,
        location_centres=[
            TourEoiLocationMapping(location=slug, centre_code=code)
            for slug, code in config.tour_eoi_location_centres
        ],
        include_guests=config.TOUR_EOI_INCLUDE_GUESTS,
        sync_enabled=config.tour_eoi_sync_enabled,
        interval_minutes=config.tour_eoi_interval_minutes,
        source=source,
    )


def read_settings(db: Session) -> TourEoiSettingsRead:
    row = db.get(TourEoiFeedSettings, 1)
    return _read(
        _snapshot(db, row),
        "database" if row else "deployment",
        has_api_key=bool(row.encrypted_key if row else settings.tour_eoi_api_key),
        revision=row.version if row else 0,
    )


def _mappings(db: Session, body: TourEoiSettingsWrite) -> str:
    pairs = [
        (p.location.strip().lower(), p.centre_code.strip().upper()) for p in body.location_centres
    ]
    raw = ",".join(f"{slug}:{code}" for slug, code in pairs)
    # The deployed parser rejects malformed slugs, codes, and duplicate slugs.
    # Compare with the requested pairs as well to disallow separator injection.
    parsed = settings.model_copy(
        update={"TOUR_EOI_LOCATION_CENTRES": raw}
    ).tour_eoi_location_centres
    if not parsed or tuple(pairs) != parsed:
        raise InvalidFeedSettings("Enter valid, unique locations and valid centre codes.")
    codes = {code for _, code in pairs}
    active = db.exec(
        select(Centre.code).where(col(Centre.code).in_(codes), col(Centre.is_active))
    ).all()
    if set(active) != codes:
        raise InvalidFeedSettings("Each location must map to an existing active SIMS centre.")
    return raw


def save_settings(db: Session, body: TourEoiSettingsWrite, actor_id: str) -> TourEoiSettingsRead:
    row = db.get(TourEoiFeedSettings, 1)
    revision = row.version if row else 0
    if body.expected_revision is not None and body.expected_revision != revision:
        raise FeedSettingsConflict
    # A previously approved and persisted destination survives removal of
    # legacy env settings. A different one must pass the operator allowlist.
    endpoint = _endpoint(body.api_url)[1]
    if row is None or endpoint != row.api_url:
        endpoint = _trusted_endpoint(body.api_url)
    if body.api_url.strip() and not endpoint:
        raise InvalidFeedSettings(
            "Use the official Tour EOI URL or the deployment-approved feed URL."
        )
    mappings = _mappings(db, body)
    previous = _snapshot(db, row)
    previous_url = _endpoint(row.api_url if row else previous.tour_eoi_api_url)[1]
    had_key = bool(row.encrypted_key if row else previous.tour_eoi_api_key)
    old_key = previous.tour_eoi_api_key
    key = old_key
    if "api_key" in body.model_fields_set:
        if body.clear_api_key:
            raise InvalidFeedSettings(
                "Enter a replacement API key or use the separate clear option."
            )
        raw = body.api_key.get_secret_value()
        key = settings.model_copy(update={"TOUR_EOI_API_KEY": raw}).tour_eoi_api_key
        if not key:
            raise InvalidFeedSettings("Enter a valid Tour EOI API key.")
    elif body.clear_api_key:
        key = ""
    elif had_key and not old_key:
        raise InvalidFeedSettings(
            "The saved API key is unavailable. Replace or explicitly clear it."
        )
    if had_key and previous_url != endpoint and key == old_key and not body.clear_api_key:
        raise InvalidFeedSettings(
            "Changing the feed URL requires a new API key or explicit clearing."
        )
    if key and not endpoint:
        raise InvalidFeedSettings("Set a feed URL before saving an API key.")
    if body.sync_enabled and not (endpoint and key):
        raise InvalidFeedSettings("Scheduled sync requires both the feed URL and an API key.")
    ciphertext = None
    if key:
        if row and row.encrypted_key and old_key == key and endpoint == previous_url:
            ciphertext = row.encrypted_key
        else:
            ciphertext = tour_eoi_credentials.protect(db, endpoint, key)
    values = dict(
        version=revision + 1,
        api_url=endpoint,
        encrypted_key=ciphertext,
        location_centres=mappings,
        legacy_location=previous.tour_eoi_location,
        legacy_centre_code=(
            previous.tour_eoi_centre_code
            if re.fullmatch(r"[A-Z0-9][A-Z0-9-]{0,9}", previous.tour_eoi_centre_code)
            else ""
        ),
        scope_legacy=(
            previous.tour_eoi_scope_legacy
            or mappings != ",".join(f"{s}:{c}" for s, c in previous.tour_eoi_location_centres)
        ),
        include_guests=body.include_guests,
        sync_enabled=body.sync_enabled,
        interval_minutes=body.interval_minutes,
    )
    # Do not let racing writers splice a token from one request into another
    # request's URL. The audit record commits atomically with the whole row.
    if row is None:
        db.add(TourEoiFeedSettings(**values))
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            raise FeedSettingsConflict from None
    else:
        written = db.execute(
            update(TourEoiFeedSettings)
            .where(
                col(TourEoiFeedSettings.id) == 1, col(TourEoiFeedSettings.version) == row.version
            )
            .values(**values)
        )
        if written.rowcount != 1:
            db.rollback()
            raise FeedSettingsConflict
    audit_service.record_registered(
        db,
        action="tour_eoi.settings_update",
        entity_type="tour_eoi_feed_settings",
        entity_id="national",
        actor_id=actor_id,
    )
    db.commit()
    return read_settings(db)
