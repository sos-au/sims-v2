"""Plain card history for one sevadar, across every card row they have had."""

from __future__ import annotations

import logging

from fastapi import HTTPException, status
from sqlalchemy import and_, func, not_, text
from sqlmodel import Session, col, select

from app.models.centre import Centre
from app.models.id_card import (
    CardHistoryCounts,
    CardHistoryItem,
    CardHistoryRead,
    IdCard,
    IdCardEvent,
    IdCardEventSource,
    IdCardEventType,
    IdCardStatus,
)
from app.models.user import User
from app.services.auth import EffectiveAccess
from app.services.card_lifecycle_rules import (
    RESET_ACTION,
    UNDO_ACTION,
    refusal_text,
    reset_refusal,
    undo_refusal,
)
from app.services.card_messages import full_name
from app.services.id_cards import card_subject
from app.services.identifiers import database_centre_id

logger = logging.getLogger(__name__)
MAX_HISTORY_ITEMS = 200
PRINT_EVENTS = (IdCardEventType.MARKED_PRINTED.value, IdCardEventType.REPRINTED.value)
# These events are written once for each of two card rows. Only the row that closed
# carries a from_status, so that one stands for the whole occurrence.
PAIRED_EVENTS = (
    IdCardEventType.QR_RESET.value,
    IdCardEventType.QR_RESET_UNDONE.value,
    IdCardEventType.NEW_CARD_ISSUED.value,
)


def _paired_duplicate():
    return and_(
        col(IdCardEvent.event_type).in_(PAIRED_EVENTS), col(IdCardEvent.from_status).is_(None)
    )


def _history_error(code: int, reason: str, fix: str) -> HTTPException:
    return HTTPException(
        status_code=code, detail=f"Card history cannot be shown because {reason}. {fix}"
    )


def sevadar_centre(db: Session, sevadar_id: str) -> Centre:
    row = db.execute(
        text(
            "SELECT m.centre_id FROM sevadar s JOIN sangat m ON m.id = s.sangat_id "
            "WHERE s.id = :sid"
        ),
        {"sid": sevadar_id},
    ).first()
    centre = db.get(Centre, row[0]) if row else None
    if centre is None:
        raise _history_error(
            status.HTTP_404_NOT_FOUND,
            "this sevadar no longer exists",
            "Refresh the page.",
        )
    return centre


def require_history_access(access: EffectiveAccess, centre: Centre) -> None:
    if access.can_access_centre(centre.id) and "id_cards.read" in access.permissions_for(centre.id):
        return
    raise _history_error(
        status.HTTP_403_FORBIDDEN,
        f"your role does not allow you to see ID cards at {centre.name}",
        "Ask your administrator for access, then try again.",
    )


def _time_zone(db: Session) -> str:
    centre = db.get(Centre, database_centre_id(db))
    if centre is None:
        logger.warning("Card history: the database centre row is missing; using UTC")
        return "UTC"
    return centre.timezone


def _count(db: Session, sevadar_id: str, *types: str) -> int:
    return db.exec(
        select(func.count())
        .select_from(IdCardEvent)
        .join(IdCard, col(IdCard.id) == col(IdCardEvent.id_card_id))
        .where(IdCard.sevadar_id == sevadar_id, col(IdCardEvent.event_type).in_(types))
        .where(not_(_paired_duplicate()))
    ).one()


def _counts(db: Session, sevadar_id: str) -> CardHistoryCounts:
    prints = _count(db, sevadar_id, *PRINT_EVENTS)
    return CardHistoryCounts(
        printed=min(prints, 1),
        reprinted=max(prints - 1, 0),
        qr_reset=_count(db, sevadar_id, IdCardEventType.QR_RESET.value),
        revoked=_count(db, sevadar_id, IdCardEventType.REVOKED.value),
        reinstated=_count(db, sevadar_id, IdCardEventType.REINSTATED.value),
        new_card_issued=_count(db, sevadar_id, IdCardEventType.NEW_CARD_ISSUED.value),
    )


def _actor_names(db: Session, user_ids: set[str]) -> dict[str, str]:
    if not user_ids:
        return {}
    rows = db.exec(
        select(User.id, User.first_name, User.last_name, User.username).where(
            col(User.id).in_(user_ids)
        )
    ).all()
    names: dict[str, str] = {}
    for user_id, first, last, username in rows:
        names[user_id] = full_name(first, last) if (first or last) else username
    return names


def _items(db: Session, sevadar_id: str) -> list[CardHistoryItem]:
    rows = db.exec(
        select(IdCardEvent, IdCard.status)
        .join(IdCard, col(IdCard.id) == col(IdCardEvent.id_card_id))
        .where(IdCard.sevadar_id == sevadar_id)
        .where(not_(_paired_duplicate()))
        .order_by(col(IdCardEvent.occurred_at).desc(), col(IdCardEvent.id).desc())
        .limit(MAX_HISTORY_ITEMS)
    ).all()
    names = _actor_names(db, {e.actor_user_id for e, _ in rows if e.actor_user_id})
    return [_item(event, card_status, names) for event, card_status in rows]


def _item(event: IdCardEvent, card_status: IdCardStatus, names: dict[str, str]) -> CardHistoryItem:
    imported = event.source == IdCardEventSource.MIGRATION
    return CardHistoryItem(
        occurred_at=event.occurred_at,
        event_type=IdCardEventType(event.event_type).value,
        actor_name=names.get(event.actor_user_id) if event.actor_user_id else None,
        print_format=event.print_format,
        same_qr_code=event.same_qr_code,
        reason_code=None if imported else event.reason_code,
        reason=None if imported else event.reason,
        card_status=IdCardStatus(card_status),
    )


def card_history(db: Session, sevadar_id: str) -> CardHistoryRead:
    subject = card_subject(db, sevadar_id)
    reset = reset_refusal(db, sevadar_id, subject)
    undo = undo_refusal(db, sevadar_id, subject)
    return CardHistoryRead(
        time_zone=_time_zone(db),
        counts=_counts(db, sevadar_id),
        items=_items(db, sevadar_id),
        reset_qr_blocked_reason=refusal_text(RESET_ACTION, reset) if reset else None,
        undo_qr_reset_blocked_reason=refusal_text(UNDO_ACTION, undo) if undo else None,
    )
