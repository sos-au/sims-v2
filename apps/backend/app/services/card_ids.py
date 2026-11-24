"""Canonical sevadar card IDs: database-centre state prefix plus a number."""

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from app.models.centre import Centre
from app.models.sevadar import Sevadar
from app.services.card_messages import refusal
from app.services.identifiers import (
    SIMSV1_STATE_PREFIXES,
    DatabaseCentreNotConfigured,
    IdentifierError,
    current_human_references,
    database_centre_id,
    database_centre_state,
    format_simsv1_card_id,
    parse_human_reference,
)

ACTION = "Create sevadar"
MISSING_STATE_MESSAGE = refusal(
    ACTION,
    "the database centre has no state, so SIMS cannot make a card ID",
    "Ask the system administrator to set the state of the database centre, then try again.",
)
NO_REFERENCE_MESSAGE = refusal(
    ACTION,
    "the sevadar has no reference number yet, so SIMS cannot make a card ID",
    "Ask the system administrator to check the sevadar number sequence, then try again.",
)
BAD_REFERENCE_MESSAGE = refusal(
    ACTION,
    "the sevadar reference number is not valid, so SIMS cannot make a card ID",
    "Ask the system administrator to check the sevadar number sequence, then try again.",
)


def clash_message(card_id: str | None) -> str:
    return refusal(
        ACTION,
        f"the card ID {card_id} is already used by another sevadar",
        "Try again. If this message comes back, ask the system administrator to check the "
        "sevadar number sequence.",
    )


class CardIdUnavailable(Exception):
    """A card ID cannot be made for this sevadar yet."""


def _state_prefix(db: Session) -> str:
    try:
        return SIMSV1_STATE_PREFIXES[database_centre_state(db)]
    except DatabaseCentreNotConfigured as exc:
        raise CardIdUnavailable(MISSING_STATE_MESSAGE) from exc


def _reference_sequence(db: Session, human_ref: str) -> int:
    centre = db.get(Centre, database_centre_id(db))
    if centre is None:
        raise CardIdUnavailable(MISSING_STATE_MESSAGE)
    try:
        _, _, sequence = parse_human_reference(
            human_ref,
            expected_entity_prefix="SVD",
            expected_centre_code=str(centre.code),
        )
    except IdentifierError as exc:
        raise CardIdUnavailable(BAD_REFERENCE_MESSAGE) from exc
    return sequence


def make_card_id(db: Session, *, simsv1_sevadar_id: int | None, human_ref: str | None) -> str:
    """Return the card ID: prefix plus the v1 number, or prefix plus a six-digit sequence."""
    prefix = _state_prefix(db)
    if simsv1_sevadar_id is not None:
        card_id = format_simsv1_card_id(database_centre_state(db), simsv1_sevadar_id)
        if card_id is None:
            raise CardIdUnavailable(MISSING_STATE_MESSAGE)
        return card_id
    if human_ref is None:
        raise CardIdUnavailable(NO_REFERENCE_MESSAGE)
    return f"{prefix}{_reference_sequence(db, human_ref):06d}"


def assign_card_id(db: Session, *, sevadar: Sevadar) -> str:
    """Set the card ID once; it never changes after that."""
    human_ref = current_human_references(db, entity_type="sevadar", entity_uuids=[sevadar.id]).get(
        sevadar.id
    )
    card_id = make_card_id(db, simsv1_sevadar_id=sevadar.simsv1_sevadar_id, human_ref=human_ref)
    if sevadar.card_id is not None and sevadar.card_id != card_id:
        raise ValueError("The card ID is already set and cannot change")
    sevadar.card_id = card_id
    db.add(sevadar)
    return card_id


def assign_card_id_for_request(db: Session, *, sevadar: Sevadar) -> str:
    """Assign the card ID and map failures to API errors; nothing is saved on failure."""
    try:
        card_id = assign_card_id(db, sevadar=sevadar)
    except CardIdUnavailable as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=clash_message(card_id)
        ) from exc
    return card_id
