"""Rules for Reinstate card and Issue new card, shared by the routes and the card screen.

The functions read the database and write nothing, so the screen flags and the route
refusals can never disagree.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlmodel import Session, col, select

from app.models.id_card import LIVE_ID_CARD_STATUSES, IdCard, IdCardEvent, IdCardEventType
from app.models.id_card import IdCardStatus as Status
from app.models.qr_credential import (
    QrCredential,
    QrCredentialRevocationReason,
    QrCredentialStatus,
)
from app.models.sevadar import Sevadar, SevadarStatus
from app.services.card_messages import CardSubject, status_label

REINSTATE_ACTION = "Reinstate card"
ISSUE_NEW_ACTION = "Issue new card"
ISSUE_NEW_FROM = frozenset({Status.REVOKED, Status.RETURNED})


@dataclass(frozen=True)
class RuleRefusal:
    reason: str
    fix: str


@dataclass(frozen=True)
class ReinstatePlan:
    earlier_status: Status
    credential: QrCredential


def _has_live_card(db: Session, sevadar_id: str) -> bool:
    return (
        db.exec(
            select(IdCard.id)
            .where(IdCard.sevadar_id == sevadar_id, col(IdCard.active_key).is_not(None))
            .limit(1)
        ).first()
        is not None
    )


def _newer_card(subject: CardSubject) -> RuleRefusal:
    return RuleRefusal(
        f"{subject.name} already has a newer card{subject.card_suffix}",
        f"Open {subject.possessive} profile to see the newer card.",
    )


def _current_card(subject: CardSubject) -> RuleRefusal:
    return RuleRefusal(
        f"{subject.name} already has a current card{subject.card_suffix}",
        f"Open {subject.possessive} profile to see the current card.",
    )


def _not_active(db: Session, sevadar_id: str, subject: CardSubject) -> RuleRefusal | None:
    if (
        db.exec(select(Sevadar.status).where(Sevadar.id == sevadar_id)).first()
        == SevadarStatus.ACTIVE
    ):
        return None
    return RuleRefusal(
        f"{subject.label} is not Active",
        f"Change {subject.possessive} sevadar status to Active on the profile, then try again.",
    )


def _revoked_from(db: Session, card_id: str) -> Status | None:
    event = db.exec(
        select(IdCardEvent)
        .where(IdCardEvent.id_card_id == card_id, IdCardEvent.event_type == IdCardEventType.REVOKED)
        .order_by(col(IdCardEvent.occurred_at).desc(), col(IdCardEvent.created_at).desc())
        .limit(1)
    ).first()
    if event is None or event.from_status is None:
        return None
    try:
        earlier = Status(event.from_status)
    except ValueError:
        return None
    return earlier if earlier in LIVE_ID_CARD_STATUSES else None


def _use_issue_new(subject: CardSubject) -> str:
    return f"Open {subject.possessive} profile and choose Issue new card instead."


def _restorable_code(db: Session, card: IdCard, subject: CardSubject) -> QrCredential | RuleRefusal:
    code = db.get(QrCredential, card.qr_credential_id) if card.qr_credential_id else None
    if code is None or code.status != QrCredentialStatus.REVOKED:
        return RuleRefusal(
            f"{subject.card} has no QR code that can be turned back on", _use_issue_new(subject)
        )
    if code.revocation_reason != QrCredentialRevocationReason.CARD_RETIRED:
        return RuleRefusal(
            f"the QR code on {subject.card} was turned off for a reason other than revoking "
            "the card",
            _use_issue_new(subject),
        )
    other = db.exec(
        select(QrCredential.id)
        .where(
            QrCredential.sevadar_id == card.sevadar_id,
            QrCredential.status == QrCredentialStatus.ACTIVE,
        )
        .limit(1)
    ).first()
    if other is not None:
        return RuleRefusal(
            f"{subject.label} already has a different working QR code", _use_issue_new(subject)
        )
    return code


def _shared_block(db: Session, card: IdCard, subject: CardSubject) -> RuleRefusal | None:
    """Checks both buttons share: no newer card, no live card, sevadar Active."""
    if card.replaced_by_id is not None:
        return _newer_card(subject)
    if _has_live_card(db, card.sevadar_id):
        return _current_card(subject)
    return _not_active(db, card.sevadar_id, subject)


def _reinstate_specifics(
    db: Session, card: IdCard, subject: CardSubject
) -> ReinstatePlan | RuleRefusal:
    earlier = _revoked_from(db, card.id)
    if earlier is None:
        return RuleRefusal(
            f"{subject.card} was revoked before SIMS recorded its earlier status",
            "Choose Issue new card instead.",
        )
    code = _restorable_code(db, card, subject)
    if isinstance(code, RuleRefusal):
        return code
    return ReinstatePlan(earlier_status=earlier, credential=code)


def _reinstate_status_block(card: IdCard, subject: CardSubject) -> RuleRefusal | None:
    if card.status == Status.REVOKED:
        return None
    label = status_label(Status(card.status).value)
    if card.status == Status.RETURNED:
        return RuleRefusal(
            f"{subject.card} is {label}, and only a revoked card can be reinstated",
            _use_issue_new(subject),
        )
    return RuleRefusal(
        f"{subject.card} is {label}, so it is not revoked",
        f"Open {subject.possessive} profile to see the current card, then try again.",
    )


def reinstate_plan(db: Session, card: IdCard, subject: CardSubject) -> ReinstatePlan | RuleRefusal:
    blocked = _reinstate_status_block(card, subject) or _shared_block(db, card, subject)
    return blocked or _reinstate_specifics(db, card, subject)


def issue_new_refusal(db: Session, card: IdCard, subject: CardSubject) -> RuleRefusal | None:
    current = Status(card.status)
    if current in LIVE_ID_CARD_STATUSES:
        return RuleRefusal(
            f"{subject.card} is {status_label(current.value)}, so it is still the current card",
            "Revoke the card first, then try again.",
        )
    if current not in ISSUE_NEW_FROM:
        return RuleRefusal(
            f"{subject.card} is {status_label(current.value)}, so a new card cannot start from it",
            f"Open {subject.possessive} profile to see the current card, then try again.",
        )
    return _shared_block(db, card, subject)


@dataclass(frozen=True)
class CardButtons:
    """Why each button is blocked for a card; None means the action is possible."""

    reinstate: RuleRefusal | None
    issue_new: RuleRefusal | None


def card_buttons(db: Session, card: IdCard, subject: CardSubject) -> CardButtons | None:
    """Rules for the screen, or None when the card has no Reinstate or Issue new buttons."""
    if card.status not in ISSUE_NEW_FROM or card.replaced_by_id is not None:
        return None
    shared = _shared_block(db, card, subject)
    reinstate = _reinstate_status_block(card, subject) or shared
    if reinstate is None:
        specifics = _reinstate_specifics(db, card, subject)
        reinstate = specifics if isinstance(specifics, RuleRefusal) else None
    return CardButtons(reinstate=reinstate, issue_new=shared)
