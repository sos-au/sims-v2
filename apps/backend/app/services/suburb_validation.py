"""Canonical suburb validation and postcode derivation."""

from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlmodel import Session, select

from app.models.centre import AustralianState
from app.models.suburb import Suburb


def validate_suburb(
    db: Session,
    *,
    suburb: str | None,
    state: str | AustralianState | None,
) -> Suburb:
    """Return the canonical suburb for a state-scoped, case-insensitive name."""
    suburb_value = (suburb or "").strip()
    if not suburb_value:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="suburb is required.",
        )
    state_value = (
        state.value if isinstance(state, AustralianState) else (state or "").strip().upper()
    )
    if not state_value:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="state is required for suburb validation.",
        )
    try:
        state_enum = AustralianState(state_value)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Invalid state: {state_value}",
        ) from exc
    canonical = db.exec(
        select(Suburb).where(
            func.lower(Suburb.name) == suburb_value.lower(),
            Suburb.state == state_enum,
        )
    ).first()
    if canonical is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Select a suburb from the canonical list for the selected state.",
        )
    return canonical


def suburb_postcode(
    db: Session,
    *,
    suburb: str | None,
    state: str | AustralianState | None,
) -> str | None:
    """Validate a suburb and return the catalogue postcode."""
    return validate_suburb(db, suburb=suburb, state=state).postcode
