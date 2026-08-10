"""Canonical QR payloads used by every physical and digital card format."""

from urllib.parse import quote

from app.core.config import settings


def public_app_origin() -> str:
    origin = settings.PUBLIC_APP_ORIGIN.strip().rstrip("/")
    if not origin:
        raise ValueError("PUBLIC_APP_ORIGIN must not be blank")
    return origin


def check_in_url(token: str) -> str:
    """Build the browser URL encoded in a card QR code."""
    return f"{public_app_origin()}/check-in?token={quote(token, safe='')}"
