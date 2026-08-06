"""Shared metadata for bounded export result sets."""

from __future__ import annotations

from typing import Any


def mark_limit_reached(scope: dict[str, Any], *, row_count: int, limit: int) -> None:
    """Expose when a bounded query may have omitted matching rows."""
    scope["row_count"] = row_count
    scope["limit_reached"] = row_count >= limit
