"""Plain card history for one sevadar, across every card row they have had."""

from __future__ import annotations

import logging
from datetime import datetime

from fastapi import HTTPException, status
from sqlalchemy import ColumnElement, and_, func, not_, text, union_all
from sqlmodel import Session, col, select

from app.core.time import as_utc
from app.models.attendance import SevadarAttendance
from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.id_card import (
    LIVE_ID_CARD_STATUSES,
    CardFaceRead,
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
from app.services.display_time import database_time_zone
from app.services.id_card_paper_print import card_return_address, get_approved_template
from app.services.id_cards import action_for_status, card_subject, sevadar_active_problem

logger = logging.getLogger(__name__)
MAX_HISTORY_ITEMS = 200
QR_CHECK_OUT_ACTION = "qr_credential.check_out"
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


def _current_card(db: Session, sevadar_id: str) -> tuple[str, str | None] | None:
    """Centre and code of the card the profile shows: the live card, else the newest
    card not cancelled. Same order as the card list: issued newest first."""
    live = col(IdCard.status).in_([s.value for s in LIVE_ID_CARD_STATUSES])
    not_cancelled = col(IdCard.status) != IdCardStatus.CANCELLED.value
    picks: tuple[ColumnElement[bool], ...] = (live, not_cancelled)
    for pick in picks:
        row = db.exec(
            select(IdCard.centre_id, IdCard.qr_credential_id)
            .where(IdCard.sevadar_id == sevadar_id, pick)
            .order_by(col(IdCard.issued_at).desc(), col(IdCard.id))
            .limit(1)
        ).first()
        if row is not None:
            return row[0], row[1]
    return None


def _card_face(db: Session, sevadar_id: str, centre_id: str | None) -> CardFaceRead:
    """The printed text, from the same template and address lines the PDF uses."""
    template = get_approved_template()
    centre = db.get(Centre, centre_id) if centre_id else None
    if centre is None:
        centre = sevadar_centre(db, sevadar_id)
    try:
        address = card_return_address(centre, template)
    except ValueError:
        # Printing refuses this centre with its own message; the screen keeps the label.
        logger.debug("Centre %s has no complete return address", centre.id)
        address = [template.return_address_label, "", ""]
    return CardFaceRead(
        sos_label=template.sos_label, centre_name=centre.name, return_address=address
    )


def _last_used_at(db: Session, code: str | None, sevadar_id: str) -> datetime | None:
    """The newest accepted QR check-in or check-out with the current card's code.

    A check-in and a lookup scan write the same audit action, so check-ins come
    from the attendance rows, which keep the code's id; check-outs are audited.
    """
    if code is None:
        return None
    used_at = func.coalesce(col(SevadarAttendance.event_time), col(SevadarAttendance.recorded_at))
    check_ins = select(func.max(used_at).label("used_at")).where(
        SevadarAttendance.sevadar_id == sevadar_id,
        SevadarAttendance.card_reference == code,
        col(SevadarAttendance.deleted_at).is_(None),
        col(SevadarAttendance.void_reason).is_(None),
        col(SevadarAttendance.superseded_by_id).is_(None),
    )
    check_outs = select(func.max(col(AuditLog.created_at)).label("used_at")).where(
        AuditLog.entity_type == "qr_credential",
        AuditLog.entity_id == code,
        AuditLog.action == QR_CHECK_OUT_ACTION,
    )
    uses = union_all(check_ins, check_outs).subquery()
    latest: datetime | None = db.exec(select(func.max(uses.c.used_at))).one()
    return as_utc(latest) if latest is not None else None


def card_history(db: Session, sevadar_id: str) -> CardHistoryRead:
    subject = card_subject(db, sevadar_id)
    current = _current_card(db, sevadar_id)
    centre_id, code = current if current else (None, None)
    reset = reset_refusal(db, sevadar_id, subject)
    undo = undo_refusal(db, sevadar_id, subject)
    inactive = sevadar_active_problem(db, sevadar_id, subject)
    mark_action = action_for_status(IdCardStatus.PRINTED)
    return CardHistoryRead(
        time_zone=database_time_zone(db).key,
        counts=_counts(db, sevadar_id),
        items=_items(db, sevadar_id),
        reset_qr_blocked_reason=refusal_text(RESET_ACTION, reset) if reset else None,
        undo_qr_reset_blocked_reason=refusal_text(UNDO_ACTION, undo) if undo else None,
        mark_printed_blocked_reason=inactive.single_text(mark_action) if inactive else None,
        last_used_at=_last_used_at(db, code, sevadar_id),
        card_face=_card_face(db, sevadar_id, centre_id),
    )
