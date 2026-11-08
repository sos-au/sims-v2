"""Card lifecycle changes that touch the QR code: reset with a reason, and undo."""

from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlmodel import Session

from app.models.id_card import (
    IdCard,
    IdCardEventSource,
    IdCardEventType,
    IdCardStatus,
    QrResetReason,
    QrResetRequest,
    QrResetUndoRequest,
)
from app.models.qr_credential import QrCredential
from app.services import audit_service
from app.services.card_lifecycle_rules import (
    RESET_ACTION,
    UNDO_ACTION,
    UndoPlan,
    live_card,
    newest_card,
    refusal_text,
    reset_refusal,
    undo_plan,
)
from app.services.card_messages import CardSubject, refusal, status_label
from app.services.card_revocation_rules import RuleRefusal
from app.services.id_cards import (
    _append_event,
    card_subject,
    start_replacement_card,
)
from app.services.qr_credentials import (
    IssuedQrCredential,
    QrCredentialNotFound,
    _lock_sevadar,
    issue_qr_credential,
    restore_previous_qr_credential,
)

CLOSING_STATUS: dict[QrResetReason, IdCardStatus] = {
    QrResetReason.CARD_DAMAGED_RETURNED: IdCardStatus.DAMAGED_RETURNED,
    QrResetReason.CARD_LOST: IdCardStatus.LOST,
    QrResetReason.OTHER: IdCardStatus.REPLACED,
}
NEEDS_CONFIRMATION = frozenset({IdCardStatus.PRINTED, IdCardStatus.ACTIVE})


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
    new = start_replacement_card(
        db, old=live, qr_credential_id=issued.credential.id, actor_id=actor_id
    )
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
        reason=_reason_text(body) or status_label(CLOSING_STATUS[body.reason_code].value),
    )


def reset_card_qr(
    db: Session, *, sevadar_id: str, body: QrResetRequest, actor_id: str
) -> IssuedQrCredential:
    """Make a new QR code. The live card row closes and a new Not printed row starts."""
    _check_reason(body)
    _lock_sevadar(db, sevadar_id)
    subject = card_subject(db, sevadar_id)
    blocked = reset_refusal(db, sevadar_id, subject)
    if blocked is not None:
        raise _refuse(status.HTTP_409_CONFLICT, refusal_text(RESET_ACTION, blocked))
    newest = newest_card(db, sevadar_id)
    live = live_card(db, sevadar_id)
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


def _restore_code(db: Session, *, sevadar_id: str, actor_id: str) -> QrCredential:
    try:
        return restore_previous_qr_credential(db, sevadar_id=sevadar_id, actor_id=actor_id)
    except QrCredentialNotFound as exc:
        nothing = undo_plan(db, sevadar_id, card_subject(db, sevadar_id))
        detail = (
            refusal_text(UNDO_ACTION, nothing) if isinstance(nothing, RuleRefusal) else str(exc)
        )
        raise _refuse(status.HTTP_409_CONFLICT, detail) from exc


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


def _reopen_plan(db: Session, *, plan: UndoPlan, actor_id: str) -> None:
    live, previous, earlier = plan.live, plan.previous, plan.earlier_status
    if live is None or previous is None or earlier is None:
        return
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
    plan = undo_plan(db, sevadar_id, subject)
    if isinstance(plan, RuleRefusal):
        raise _refuse(status.HTTP_409_CONFLICT, refusal_text(UNDO_ACTION, plan))
    if plan.live is not None:
        _require_confirmation(plan.live, subject, body)
    restored = _restore_code(db, sevadar_id=sevadar_id, actor_id=actor_id)
    _reopen_plan(db, plan=plan, actor_id=actor_id)
    return restored
