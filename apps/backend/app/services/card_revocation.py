"""Reinstate a revoked card, or issue a new card for a revoked or returned one."""

from __future__ import annotations

from fastapi import HTTPException, status
from sqlmodel import Session

from app.models.id_card import (
    CardLifecycleRequest,
    IdCard,
    IdCardDetail,
    IdCardEventSource,
    IdCardEventType,
    IdCardStatus,
)
from app.models.qr_credential import QrCredential, QrCredentialKind, QrCredentialStatus
from app.services import audit_service
from app.services.card_messages import CardSubject, refusal
from app.services.card_revocation_rules import (
    ISSUE_NEW_ACTION,
    REINSTATE_ACTION,
    ReinstatePlan,
    RuleRefusal,
    issue_new_refusal,
    reinstate_plan,
)
from app.services.id_cards import (
    _append_event,
    _locked_card,
    card_subject,
    get_id_card_detail,
    start_replacement_card,
)
from app.services.qr_credentials import (
    QrCredentialNotFound,
    _lock_sevadar,
    _record_lifecycle_event,
    issue_qr_credential,
    revoke_qr_credentials,
)


def _conflict(action: str, problem: RuleRefusal) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=refusal(action, problem.reason, problem.fix),
    )


def _lock(db: Session, card_id: str, action: str) -> tuple[IdCard, CardSubject]:
    card = _locked_card(db, card_id, action=action)
    _lock_sevadar(db, card.sevadar_id)
    return card, card_subject(db, card.sevadar_id)


def _bring_back_code(db: Session, code: QrCredential, actor_id: str) -> None:
    code.status = QrCredentialStatus.ACTIVE
    code.active_key = code.sevadar_id if code.kind == QrCredentialKind.OPAQUE else None
    code.revoked_at = None
    code.revocation_reason = None
    code.updated_by = actor_id
    db.add(code)
    db.flush()
    _record_lifecycle_event(
        db, credential=code, action="qr_credential.restore", actor_id=actor_id, reason="reinstated"
    )


def reinstate_card(
    db: Session, *, card_id: str, body: CardLifecycleRequest, actor_id: str
) -> IdCardDetail:
    """Put the revoked card and its same QR code back, as they were before the revoke."""
    card, subject = _lock(db, card_id, REINSTATE_ACTION)
    plan = reinstate_plan(db, card, subject)
    if not isinstance(plan, ReinstatePlan):
        raise _conflict(REINSTATE_ACTION, plan)
    _bring_back_code(db, plan.credential, actor_id)
    card.status = plan.earlier_status
    card.active_key = card.sevadar_id
    card.updated_by = actor_id
    db.add(card)
    _append_event(
        db,
        card=card,
        event_type=IdCardEventType.REINSTATED,
        actor_id=actor_id,
        source=IdCardEventSource.API,
        reason=body.reason,
        from_status=IdCardStatus.REVOKED.value,
        qr_credential_id=card.qr_credential_id,
    )
    audit_service.record_registered(
        db,
        action="id_card.reinstate",
        entity_type="id_card",
        entity_id=card.id,
        actor_id=actor_id,
        centre_id=card.centre_id,
        field="status",
        old_value=IdCardStatus.REVOKED.value,
        new_value=plan.earlier_status.value,
        reason=body.reason,
    )
    db.commit()
    return get_id_card_detail(db, card.id)


def _start_new_row(db: Session, *, old: IdCard, actor_id: str) -> IdCard:
    # A leftover working code is turned off first, so the new code is not linked as a
    # replacement and the profile does not offer Undo QR reset.
    try:
        revoke_qr_credentials(
            db, sevadar_id=old.sevadar_id, actor_id=actor_id, reason="card_retired"
        )
    except QrCredentialNotFound:
        pass
    issued = issue_qr_credential(
        db, sevadar_id=old.sevadar_id, centre_id=old.centre_id, actor_id=actor_id
    )
    old.updated_by = actor_id
    return start_replacement_card(
        db, old=old, qr_credential_id=issued.credential.id, actor_id=actor_id
    )


def issue_new_card(
    db: Session, *, card_id: str, body: CardLifecycleRequest, actor_id: str
) -> IdCardDetail:
    """Start a new Not printed card with a new QR code. The card ID does not change."""
    old, subject = _lock(db, card_id, ISSUE_NEW_ACTION)
    problem = issue_new_refusal(db, old, subject)
    if problem is not None:
        raise _conflict(ISSUE_NEW_ACTION, problem)
    old_status = IdCardStatus(old.status)
    new = _start_new_row(db, old=old, actor_id=actor_id)
    for card, origin in ((old, old_status.value), (new, None)):
        _append_event(
            db,
            card=card,
            event_type=IdCardEventType.NEW_CARD_ISSUED,
            actor_id=actor_id,
            source=IdCardEventSource.API,
            reason=body.reason,
            from_status=origin,
            qr_credential_id=new.qr_credential_id,
        )
    audit_service.record_registered(
        db,
        action="id_card.issue_new",
        entity_type="id_card",
        entity_id=old.id,
        actor_id=actor_id,
        centre_id=old.centre_id,
        field="replaced_by_id",
        old_value=None,
        new_value=new.id,
        reason=body.reason,
    )
    db.commit()
    return get_id_card_detail(db, new.id)
