"""Rules for Reset QR code and Undo QR reset, shared by the routes and the card history screen.

The functions read the database and write nothing, so the screen flags and the route
refusals can never disagree. Checks that need the request body (the typed reason, the
confirmation for a Printed or Given-to-sevadar card) stay with the routes.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlmodel import Session, col, select

from app.models.id_card import IdCard, IdCardEvent, IdCardEventType, IdCardStatus
from app.models.qr_credential import QrCredential, QrCredentialStatus
from app.services.card_messages import CardSubject, refusal, status_label
from app.services.card_revocation_rules import RuleRefusal
from app.services.id_cards import _locked_card
from app.services.qr_credentials import can_restore_previous_qr_credential

RESET_ACTION = "Reset QR code"
UNDO_ACTION = "Undo QR reset"
RESET_EVENTS = (IdCardEventType.QR_RESET.value, IdCardEventType.QR_RESET_UNDONE.value)


@dataclass(frozen=True)
class UndoPlan:
    """What undo would change. `live` is None when the sevadar has no card row at all."""

    live: IdCard | None
    previous: IdCard | None
    earlier_status: IdCardStatus | None


def refusal_text(action: str, rule: RuleRefusal) -> str:
    if not rule.fix:
        return f"{action} cannot be completed because {rule.reason}."
    return refusal(action, rule.reason, rule.fix)


def newest_card(db: Session, sevadar_id: str) -> IdCard | None:
    """The newest row that is or was a real card; undo leaves a newer Cancelled row behind."""
    return db.exec(
        select(IdCard)
        .where(IdCard.sevadar_id == sevadar_id, IdCard.status != IdCardStatus.CANCELLED)
        .order_by(
            col(IdCard.issued_at).desc(), col(IdCard.created_at).desc(), col(IdCard.id).desc()
        )
        .limit(1)
    ).first()


def has_card_row(db: Session, sevadar_id: str) -> bool:
    return (
        db.exec(select(IdCard.id).where(IdCard.sevadar_id == sevadar_id).limit(1)).first()
        is not None
    )


def live_card(db: Session, sevadar_id: str, *, lock: bool = False) -> IdCard | None:
    query = (
        select(IdCard)
        .where(IdCard.sevadar_id == sevadar_id, col(IdCard.active_key).is_not(None))
        .limit(1)
    )
    return db.exec(query.with_for_update() if lock else query).first()


def reset_refusal(db: Session, sevadar_id: str, subject: CardSubject) -> RuleRefusal | None:
    """Reset needs the live card, or no card row at all (a profile that never had a card)."""
    if live_card(db, sevadar_id) is not None or not has_card_row(db, sevadar_id):
        return None
    newest = newest_card(db, sevadar_id)
    if newest is not None and newest.status in (IdCardStatus.REVOKED, IdCardStatus.RETURNED):
        return RuleRefusal(
            f"{subject.card} is {status_label(IdCardStatus(newest.status).value)}",
            f"Open {subject.possessive} profile and choose Reinstate card or Issue new card "
            "instead.",
        )
    return RuleRefusal(
        f"{subject.name} has no current card{subject.card_suffix}",
        f"Ask the system administrator to check {subject.possessive} card, then try again.",
    )


def nothing_to_undo(subject: CardSubject) -> RuleRefusal:
    return RuleRefusal(
        f"{subject.possessive} QR code has not been reset since it was last changed, "
        "so there is nothing to undo",
        "",
    )


def _event_before_reset(db: Session, card_id: str, *, with_origin: bool) -> IdCardEvent | None:
    query = select(IdCardEvent).where(IdCardEvent.id_card_id == card_id)
    if with_origin:
        query = query.where(
            IdCardEvent.event_type == IdCardEventType.QR_RESET,
            col(IdCardEvent.from_status).is_not(None),
        )
    else:
        query = query.where(col(IdCardEvent.event_type).in_(RESET_EVENTS))
    return db.exec(
        query.order_by(
            col(IdCardEvent.occurred_at).desc(), col(IdCardEvent.created_at).desc()
        ).limit(1)
    ).first()


def status_before_reset(db: Session, card_id: str) -> IdCardStatus | None:
    event = _event_before_reset(db, card_id, with_origin=True)
    return IdCardStatus(event.from_status) if event and event.from_status else None


def _matching_codes(db: Session, live: IdCard, previous: IdCard) -> bool:
    """The restore must bring back exactly the previous row's code."""
    active = db.get(QrCredential, live.qr_credential_id) if live.qr_credential_id else None
    return not (
        active is None
        or active.status != QrCredentialStatus.ACTIVE
        or active.replacement_for_id is None
        or active.replacement_for_id != previous.qr_credential_id
    )


def _undoable_previous(
    db: Session, live: IdCard, *, lock: bool
) -> tuple[IdCard, IdCardStatus] | None:
    last = _event_before_reset(db, live.id, with_origin=False)
    if live.replaces_id is None or last is None or last.event_type != IdCardEventType.QR_RESET:
        return None
    # The route path keeps the locked read and its "card no longer exists" refusal.
    previous = (
        _locked_card(db, live.replaces_id, action=UNDO_ACTION)
        if lock
        else db.get(IdCard, live.replaces_id)
    )
    if previous is None:
        return None
    earlier = status_before_reset(db, previous.id)
    if previous.replaced_by_id != live.id or earlier is None:
        return None
    if not _matching_codes(db, live, previous):
        return None
    return previous, earlier


def undo_plan(
    db: Session, sevadar_id: str, subject: CardSubject, *, lock: bool = False
) -> UndoPlan | RuleRefusal:
    live = live_card(db, sevadar_id, lock=lock)
    if live is None:
        if has_card_row(db, sevadar_id):
            return nothing_to_undo(subject)
        found = None
    else:
        found = _undoable_previous(db, live, lock=lock)
        if found is None:
            return nothing_to_undo(subject)
    if not can_restore_previous_qr_credential(db, sevadar_id):
        return nothing_to_undo(subject)
    return UndoPlan(live, found[0] if found else None, found[1] if found else None)


def undo_refusal(db: Session, sevadar_id: str, subject: CardSubject) -> RuleRefusal | None:
    plan = undo_plan(db, sevadar_id, subject)
    return plan if isinstance(plan, RuleRefusal) else None
