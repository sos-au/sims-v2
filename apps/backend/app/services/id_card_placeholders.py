"""Versioned, non-member placeholder artwork for physical card output."""

from __future__ import annotations

from pathlib import Path

PLACEHOLDER_MALE = "PLACEHOLDER_MALE"
PLACEHOLDER_FEMALE = "PLACEHOLDER_FEMALE"
PLACEHOLDER_NEUTRAL = "PLACEHOLDER_NEUTRAL"
PLACEHOLDER_SOURCES = frozenset({PLACEHOLDER_MALE, PLACEHOLDER_FEMALE, PLACEHOLDER_NEUTRAL})

_ASSET_DIR = Path(__file__).resolve().parent.parent / "assets" / "id_card_placeholders"
_ASSETS = {
    PLACEHOLDER_MALE: _ASSET_DIR / "placeholder_male_v1.png",
    PLACEHOLDER_FEMALE: _ASSET_DIR / "placeholder_female_v1.png",
    PLACEHOLDER_NEUTRAL: _ASSET_DIR / "placeholder_neutral_v1.png",
}


def source_for_gender(gender: str | None) -> str:
    if gender == "MALE":
        return PLACEHOLDER_MALE
    if gender == "FEMALE":
        return PLACEHOLDER_FEMALE
    return PLACEHOLDER_NEUTRAL


def load_placeholder(source: str) -> tuple[bytes, str]:
    path = _ASSETS.get(source)
    if path is None:
        raise ValueError("Unknown ID-card placeholder source.")
    try:
        return path.read_bytes(), ".png"
    except OSError as exc:
        raise RuntimeError(f"ID-card placeholder asset is unavailable: {source}") from exc
