"""Card lifecycle changes that touch the QR code: reset with a reason, and undo."""

from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlmodel import Session, col, select

from app.core.time import utc_now
from app.models.id_card import (
    IdCard,
    IdCardEvent,
    IdCardEventSource,
    IdCardEventType,
    IdCardStatus,
    QrResetReason,
    QrResetRequest,
    QrResetUndoRequest,
)
from app.models.qr_credential import QrCredential, QrCredentialStatus
from app.services import audit_service
from app.services.card_messages import CardSubject, refusal, status_label
from app.services.id_cards import _append_event, _locked_card, card_subject
from app.services.qr_credentials import (
    IssuedQrCredential,
    QrCredentialNotFound,
    _lock_sevadar,
    issue_qr_credential,
    restore_previous_qr_credential,
)

RESET_ACTION = "Reset QR code"
UNDO_ACTION = "Undo QR reset"
CLOSING_STATUS: dict[QrResetReason, IdCardStatus] = {
    QrResetReason.CARD_DAMAGED_RETURNED: IdCardStatus.DAMAGED_RETURNED,
    QrResetReason.CARD_LOST: IdCardStatus.LOST,
    QrResetReason.OTHER: IdCardStatus.REPLACED,
}
NEEDS_CONFIRMATION = frozenset({IdCardStatus.PRINTED, IdCardStatus.ACTIVE})
RESET_EVENTS = (IdCardEventType.QR_RESET.value, IdCardEventType.QR_RESET_UNDONE.value)


def _refuse(code: int, detail: str) -> HTTPException:
    return HTTPException(status_code=code, detail=detail)


def _reason_text(body: QrResetRequest) -> str | None:
    return (body.reason or "").strip() or None


def _check_reason(body: QrResetRequest) -> None:
    if body.reason_code == QrResetReason.OTHER and _reason_text(body) is None:
        raise _refuse(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            refusal(
                RESET_ACTION,
                "the reason is Other but no reason was typed",
                "Type the reason, then try again.",
            ),
        )


def _nothing_to_undo(subject: CardSubject) -> HTTPException:
    return _refuse(
        status.HTTP_409_CONFLICT,
        f"{UNDO_ACTION} cannot be completed because {subject.possessive} QR code has not "
        "been reset since it was last changed, so there is nothing to undo.",
    )


def _newest_card(db: Session, sevadar_id: str) -> IdCard | None:
    return db.exec(
        select(IdCard)
        .where(IdCard.sevadar_id == sevadar_id)
        .order_by(
            col(IdCard.issued_at).desc(), col(IdCard.created_at).desc(), col(IdCard.id).desc()
        )
        .limit(1)
        .with_for_update()
    ).first()


def _home_centre_id(db: Session, sevadar_id: str) -> str:
    row = db.execute(
        text(
            "SELECT m.centre_id FROM sevadar s JOIN sangat m ON m.id = s.sangat_id "
            "WHERE s.id = :sid"
        ),
        {"sid": sevadar_id},
    ).first()
    if row is None:
        raise QrCredentialNotFound("Sevadar not found")
    return str(row[0])


def _refuse_closed_card(card: IdCard, subject: CardSubject) -> None:
    if card.status not in (IdCardStatus.REVOKED, IdCardStatus.RETURNED):
        return
    raise _refuse(
        status.HTTP_409_CONFLICT,
        refusal(
            RESET_ACTION,
            f"{subject.card} is {status_label(IdCardStatus(card.status).value)}",
            f"Open {subject.possessive} profile and choose Reinstate card or Issue new card "
            "instead.",
        ),
    )


def _close_and_replace(
    db: Session,
    *,
    live: IdCard,
    issued: IssuedQrCredential,
    body: QrResetRequest,
    actor_id: str,
) -> IdCard:
    from_status = IdCardStatus(live.status)
    live.status = CLOSING_STATUS[body.reason_code]
    live.active_key = None
    live.updated_by = actor_id
    db.add(live)
    db.flush()
    new = IdCard(
        centre_id=live.centre_id,
        sevadar_id=live.sevadar_id,
        status=IdCardStatus.DRAFT,
        issued_at=utc_now(),
        qr_credential_id=issued.credential.id,
        replaces_id=live.id,
        active_key=live.sevadar_id,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(new)
    db.flush()
    live.replaced_by_id = new.id
    db.add(live)
    _record_reset_events(
        db, live=live, new=new, from_status=from_status, body=body, actor_id=actor_id
    )
    return new


def _record_reset_events(
    db: Session,
    *,
    live: IdCard,
    new: IdCard,
    from_status: IdCardStatus,
    body: QrResetRequest,
    actor_id: str,
) -> None:
    for card, origin in ((live, from_status.value), (new, None)):
        _append_event(
            db,
            card=card,
            event_type=IdCardEventType.QR_RESET,
            actor_id=actor_id,
            source=IdCardEventSource.API,
            reason=_reason_text(body),
            reason_code=body.reason_code.value,
            from_status=origin,
            qr_credential_id=new.qr_credential_id,
        )
    audit_service.record_registered(
        db,
        action="id_card.qr_reset",
        entity_type="id_card",
        entity_id=live.id,
        actor_id=actor_id,
        centre_id=live.centre_id,
        field="status",
        old_value=from_status.value,
        new_value=IdCardStatus(live.status).value,
        reason=body.reason_code.value,
    )


def reset_card_qr(
    db: Session, *, sevadar_id: str, body: QrResetRequest, actor_id: str
) -> IssuedQrCredential:
    """Make a new QR code. The live card row closes and a new Not printed row starts."""
    _check_reason(body)
    _lock_sevadar(db, sevadar_id)
    subject = card_subject(db, sevadar_id)
    newest = _newest_card(db, sevadar_id)
    if newest is not None:
        _refuse_closed_card(newest, subject)
    live = _live_card(db, sevadar_id)
    if live is None:
        return issue_qr_credential(
            db,
            sevadar_id=sevadar_id,
            centre_id=newest.centre_id if newest else _home_centre_id(db, sevadar_id),
            actor_id=actor_id,
        )
    issued = issue_qr_credential(
        db, sevadar_id=sevadar_id, centre_id=live.centre_id, actor_id=actor_id
    )
    _close_and_replace(db, live=live, issued=issued, body=body, actor_id=actor_id)
    return issued


def _last_reset_event(db: Session, card_id: str) -> IdCardEvent | None:
    return db.exec(
        select(IdCardEvent)
        .where(IdCardEvent.id_card_id == card_id, col(IdCardEvent.event_type).in_(RESET_EVENTS))
        .order_by(col(IdCardEvent.occurred_at).desc(), col(IdCardEvent.created_at).desc())
        .limit(1)
    ).first()


def _status_before_reset(db: Session, card_id: str) -> IdCardStatus | None:
    event = db.exec(
        select(IdCardEvent)
        .where(
            IdCardEvent.id_card_id == card_id,
            IdCardEvent.event_type == IdCardEventType.QR_RESET,
            col(IdCardEvent.from_status).is_not(None),
        )
        .order_by(col(IdCardEvent.occurred_at).desc(), col(IdCardEvent.created_at).desc())
        .limit(1)
    ).first()
    return IdCardStatus(event.from_status) if event and event.from_status else None


def _live_card(db: Session, sevadar_id: str) -> IdCard | None:
    return db.exec(
        select(IdCard)
        .where(IdCard.sevadar_id == sevadar_id, col(IdCard.active_key).is_not(None))
        .limit(1)
        .with_for_update()
    ).first()


def _restore_code(db: Session, *, sevadar_id: str, actor_id: str) -> QrCredential:
    try:
        return restore_previous_qr_credential(db, sevadar_id=sevadar_id, actor_id=actor_id)
    except QrCredentialNotFound as exc:
        raise _nothing_to_undo(card_subject(db, sevadar_id)) from exc


def _require_confirmation(live: IdCard, subject: CardSubject, body: QrResetUndoRequest) -> None:
    if live.status not in NEEDS_CONFIRMATION or body.confirm_cancel_printed:
        return
    new_card = f"{subject.possessive} new card"
    if subject.card_id:
        new_card = f"{new_card} (card {subject.card_id})"
    done = "printed" if live.status == IdCardStatus.PRINTED else f"given to {subject.name}"
    raise _refuse(
        status.HTTP_409_CONFLICT,
        refusal(
            UNDO_ACTION,
            f"{new_card} was already {done}",
            "Confirm that the new card can stop working, then try again.",
        ),
    )


def _undoable_previous(
    db: Session, live: IdCard, subject: CardSubject
) -> tuple[IdCard, IdCardStatus]:
    last = _last_reset_event(db, live.id)
    if live.replaces_id is None or last is None or last.event_type != IdCardEventType.QR_RESET:
        raise _nothing_to_undo(subject)
    previous = _locked_card(db, live.replaces_id, action=UNDO_ACTION)
    earlier = _status_before_reset(db, previous.id)
    if previous.replaced_by_id != live.id or earlier is None:
        raise _nothing_to_undo(subject)
    _require_matching_codes(db, live, previous, subject)
    return previous, earlier


def _require_matching_codes(
    db: Session, live: IdCard, previous: IdCard, subject: CardSubject
) -> None:
    """The restore must bring back exactly the previous row's code."""
    active = db.get(QrCredential, live.qr_credential_id) if live.qr_credential_id else None
    if (
        active is None
        or active.status != QrCredentialStatus.ACTIVE
        or active.replacement_for_id is None
        or active.replacement_for_id != previous.qr_credential_id
    ):
        raise _nothing_to_undo(subject)


def _reopen_previous(
    db: Session, *, live: IdCard, previous: IdCard, earlier: IdCardStatus, actor_id: str
) -> None:
    cancelled_from = IdCardStatus(live.status)
    live.status = IdCardStatus.CANCELLED
    live.active_key = None
    live.updated_by = actor_id
    db.add(live)
    db.flush()
    previous.status = earlier
    previous.active_key = previous.sevadar_id
    previous.replaced_by_id = None
    previous.updated_by = actor_id
    db.add(previous)
    for card in (live, previous):
        _append_event(
            db,
            card=card,
            event_type=IdCardEventType.QR_RESET_UNDONE,
            actor_id=actor_id,
            source=IdCardEventSource.API,
            from_status=cancelled_from.value if card is live else None,
            qr_credential_id=live.qr_credential_id,
        )
    audit_service.record_registered(
        db,
        action="id_card.qr_reset_undo",
        entity_type="id_card",
        entity_id=live.id,
        actor_id=actor_id,
        centre_id=live.centre_id,
        field="status",
        old_value=cancelled_from.value,
        new_value=IdCardStatus.CANCELLED.value,
    )


def undo_card_qr_reset(
    db: Session, *, sevadar_id: str, body: QrResetUndoRequest, actor_id: str
) -> QrCredential:
    """Put the previous QR code and card row back. The newer row is closed as Cancelled."""
    _lock_sevadar(db, sevadar_id)
    subject = card_subject(db, sevadar_id)
    live = _live_card(db, sevadar_id)
    if live is None:
        if _newest_card(db, sevadar_id) is not None:
            raise _nothing_to_undo(subject)
        return _restore_code(db, sevadar_id=sevadar_id, actor_id=actor_id)
    previous, earlier = _undoable_previous(db, live, subject)
    _require_confirmation(live, subject, body)
    restored = _restore_code(db, sevadar_id=sevadar_id, actor_id=actor_id)
    _reopen_previous(db, live=live, previous=previous, earlier=earlier, actor_id=actor_id)
    return restored
