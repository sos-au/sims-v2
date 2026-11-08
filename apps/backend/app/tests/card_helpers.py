"""Test helpers that give a sevadar a card ID and its first card row."""

from __future__ import annotations

from sqlmodel import Session

from app.models.centre import Centre
from app.models.id_card import IdCard, IdCardEventSource
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.services.card_ids import assign_card_id
from app.services.id_cards import create_initial_card
from app.services.identifiers import allocate_human_reference_for_request


def give_card(session: Session, sevadar: Sevadar, centre_id: str) -> IdCard:
    """Assign the card ID (if missing) and create the DRAFT card row."""
    allocate_human_reference_for_request(
        session,
        entity_type="sevadar",
        entity_uuid=sevadar.id,
        centre_id=centre_id,
        writer_id="test",
    )
    if sevadar.card_id is None:
        assign_card_id(session, sevadar=sevadar)
        session.flush()
    card = create_initial_card(
        session,
        sevadar=sevadar,
        centre_id=centre_id,
        actor_id="test",
        source=IdCardEventSource.SYSTEM,
    )
    session.commit()
    session.refresh(sevadar)
    session.refresh(card)
    return card


def make_sevadar_with_card(
    session: Session,
    centre: Centre,
    *,
    first_name: str = "Card",
    last_name: str = "Holder",
    gender: GenderEnum = GenderEnum.FEMALE,
    simsv1_sevadar_id: int | None = 4242,
    status: SevadarStatus = SevadarStatus.ACTIVE,
) -> tuple[Sevadar, IdCard]:
    sangat = Sangat(centre_id=centre.id, first_name=first_name, last_name=last_name, gender=gender)
    session.add(sangat)
    session.flush()
    sevadar = Sevadar(sangat_id=sangat.id, status=status, simsv1_sevadar_id=simsv1_sevadar_id)
    session.add(sevadar)
    session.flush()
    return sevadar, give_card(session, sevadar, centre.id)
