"""Rules for Reinstate card and Issue new card, shared by the routes and the card screen.

The functions read the database and write nothing, so the screen flags and the route
refusals can never disagree.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlmodel import Session, col, select

from app.models.id_card import LIVE_ID_CARD_STATUSES, IdCard, IdCardEvent, IdCardEventType
from app.models.id_card import IdCardStatus as Status
from app.models.qr_credential import QrCredential, QrCredentialStatus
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


def _card_id_suffix(subject: CardSubject) -> str:
    return f" (card {subject.card_id})" if subject.card_id else ""


def _newer_card(subject: CardSubject) -> RuleRefusal:
    return RuleRefusal(
        f"{subject.name} already has a newer card{_card_id_suffix(subject)}",
        "Use the newer card instead.",
    )


def _current_card(subject: CardSubject) -> RuleRefusal:
    return RuleRefusal(
        f"{subject.name} already has a current card{_card_id_suffix(subject)}",
        "Use the current card instead.",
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


def _restorable_code(db: Session, card: IdCard) -> QrCredential | None:
    if card.qr_credential_id is None:
        return None
    code = db.get(QrCredential, card.qr_credential_id)
    if code is None or code.status != QrCredentialStatus.REVOKED:
        return None
    active = db.exec(
        select(QrCredential.id)
        .where(
            QrCredential.sevadar_id == card.sevadar_id,
            QrCredential.status == QrCredentialStatus.ACTIVE,
        )
        .limit(1)
    ).first()
    return None if active is not None else code


def reinstate_plan(db: Session, card: IdCard, subject: CardSubject) -> ReinstatePlan | RuleRefusal:
    if card.status != Status.REVOKED:
        return RuleRefusal(
            f"{subject.card} is {status_label(Status(card.status).value)}, so it is not revoked",
            f"Open {subject.possessive} profile to see the current card, then try again.",
        )
    if card.replaced_by_id is not None:
        return _newer_card(subject)
    if _has_live_card(db, card.sevadar_id):
        return _current_card(subject)
    inactive = _not_active(db, card.sevadar_id, subject)
    if inactive is not None:
        return inactive
    earlier = _revoked_from(db, card.id)
    if earlier is None:
        return RuleRefusal(
            f"{subject.card} was revoked before SIMS recorded its earlier status",
            "Choose Issue new card instead.",
        )
    code = _restorable_code(db, card)
    if code is None:
        return RuleRefusal(
            f"the QR code on {subject.card} cannot be brought back",
            "Choose Issue new card instead.",
        )
    return ReinstatePlan(earlier_status=earlier, credential=code)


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
    if card.replaced_by_id is not None:
        return _newer_card(subject)
    if _has_live_card(db, card.sevadar_id):
        return _current_card(subject)
    return _not_active(db, card.sevadar_id, subject)


def card_flags(db: Session, card: IdCard, subject: CardSubject) -> tuple[bool, bool]:
    """Return (can_reinstate, can_issue_new) for the card screen."""
    if card.status not in ISSUE_NEW_FROM or card.replaced_by_id is not None:
        return False, False
    can_issue = issue_new_refusal(db, card, subject) is None
    can_reinstate = (
        card.status == Status.REVOKED
        and can_issue
        and isinstance(reinstate_plan(db, card, subject), ReinstatePlan)
    )
    return can_reinstate, can_issue
