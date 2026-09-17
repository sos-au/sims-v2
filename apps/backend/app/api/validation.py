"""Small reusable validators for API boundary fields."""

from __future__ import annotations

from typing import Any, Optional


def require_text(field: str):
    """Reject a supplied value that is missing or contains only whitespace."""

    def check(value: Optional[str]) -> Optional[str]:
        if value is None:
            raise ValueError(f"{field} is required.")
        value = value.strip()
        if not value:
            raise ValueError(f"{field} must contain text.")
        return value

    return check


def reject_null(field: str):
    """Reject an explicit null while allowing an omitted PATCH field."""

    def check(value: Any) -> Any:
        if value is None:
            raise ValueError(f"{field} is required.")
        return value

    return check
