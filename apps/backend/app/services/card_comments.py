"""Add a free-text comment to one card or to many cards in one go."""

from __future__ import annotations

from fastapi import HTTPException, status
from sqlmodel import Session, col, select

from app.models.centre import Centre
from app.models.id_card import IdCard, IdCardDetail, IdCardEventSource, IdCardEventType
from app.services import audit_service
from app.services.auth import EffectiveAccess
from app.services.card_messages import NOTHING_CHANGED, bulk_refusal, refusal
from app.services.card_messages import sevadar_label as label_for
from app.services.id_cards import _append_event, card_subject, get_id_card_detail

ACTION = "Add comment"
PERMISSION = "id_cards.write"


def _missing(total: int) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=refusal(
            ACTION,
            "this ID card no longer exists"
            if total == 1
            else "one of the selected cards no longer exists",
            "Refresh the page, then try again."
            if total == 1
            else f"Refresh the page, then try again. {NOTHING_CHANGED}",
        ),
    )


def _lock_cards(db: Session, card_ids: list[str]) -> list[IdCard]:
    found = db.exec(
        select(IdCard).where(col(IdCard.id).in_(card_ids)).with_for_update().limit(len(card_ids))
    ).all()
    by_id = {card.id: card for card in found}
    if len(by_id) != len(card_ids):
        raise _missing(len(card_ids))
    return [by_id[card_id] for card_id in card_ids]


def _centre_name(db: Session, centre_id: str) -> str:
    centre = db.get(Centre, centre_id)
    return centre.name if centre is not None else "this centre"


def _refuse_out_of_scope(db: Session, access: EffectiveAccess, cards: list[IdCard]) -> None:
    refused = [
        card
        for card in cards
        if not access.can_access_centre(card.centre_id)
        or PERMISSION not in access.permissions_for(card.centre_id)
    ]
    if not refused:
        return
    if len(cards) == 1:
        card = refused[0]
        subject = card_subject(db, card.sevadar_id)
        centre = _centre_name(db, card.centre_id)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=refusal(
                ACTION,
                f"your role does not allow adding comments to {subject.card} at {centre}",
                f"Ask your administrator for access to {centre}, then try again.",
            ),
        )
    listed: list[tuple[str, str]] = []
    for card in refused:
        subject = card_subject(db, card.sevadar_id)
        reason = f"your role does not allow comments at {_centre_name(db, card.centre_id)}"
        listed.append((label_for(subject.first_name, subject.last_name, subject.card_id), reason))
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=bulk_refusal(
            ACTION,
            listed,
            len(cards),
            "Remove these cards from your selection, or ask your administrator for access. "
            "Then try again.",
        ),
    )


def add_comments(
    db: Session,
    *,
    access: EffectiveAccess,
    card_ids: list[str],
    comment: str,
    actor_id: str,
    source: IdCardEventSource = IdCardEventSource.UI,
) -> list[IdCardDetail]:
    """Check every card first; write nothing unless all of them pass."""
    unique_ids = list(dict.fromkeys(card_ids))
    try:
        cards = _lock_cards(db, unique_ids)
        _refuse_out_of_scope(db, access, cards)
        for card in cards:
            _write_comment(db, card=card, comment=comment, actor_id=actor_id, source=source)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return [get_id_card_detail(db, card_id) for card_id in unique_ids]


def _write_comment(
    db: Session, *, card: IdCard, comment: str, actor_id: str, source: IdCardEventSource
) -> None:
    old = card.comments
    card.comments = comment
    card.updated_by = actor_id
    db.add(card)
    _append_event(
        db,
        card=card,
        event_type=IdCardEventType.COMMENT,
        actor_id=actor_id,
        source=source,
        reason=comment,
    )
    audit_service.record_registered(
        db,
        action="id_card.comment",
        entity_type="id_card",
        entity_id=card.id,
        actor_id=actor_id,
        centre_id=card.centre_id,
        field="comments",
        old_value=old,
        new_value=comment,
    )
