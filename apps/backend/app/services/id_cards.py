"""ID-card register service — issue, transition, list (Plan 08 Package 2a)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from fastapi import HTTPException, status
from sqlalchemy import func, text
from sqlalchemy import select as sa_select
from sqlmodel import Session, col, select

from app.core.sql import cast_text_expr, concat_expr
from app.core.time import utc_now
from app.models.id_card import (
    LIVE_ID_CARD_STATUSES,
    IdCard,
    IdCardBatch,
    IdCardBatchItem,
    IdCardDetail,
    IdCardEvent,
    IdCardEventRead,
    IdCardEventSource,
    IdCardEventType,
    IdCardHandoverTo,
    IdCardListResponse,
    IdCardOutputFormat,
    IdCardRead,
    IdCardStatus,
    IdCardTransition,
    PrintFormat,
    ReprintReason,
)
from app.models.qr_credential import QrCredential, QrCredentialKind, QrCredentialStatus
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.services import audit_service
from app.services.card_messages import (
    CardProblem,
    CardSubject,
    active_problem,
    problems_text,
    refusal,
    status_label,
)
from app.services.card_revocation_rules import (
    ISSUE_NEW_ACTION,
    REINSTATE_ACTION,
    card_buttons,
)
from app.services.files import photo_url as _photo_url
from app.services.identifiers import current_human_references
from app.services.qr_credentials import (
    QrCredentialNotFound,
    revoke_qr_credentials,
)

# PRINTED is not listed: mark printed accepts every live status (see _mark_printed).
ALLOWED_TRANSITIONS: dict[IdCardStatus, frozenset[IdCardStatus]] = {
    IdCardStatus.DRAFT: frozenset({IdCardStatus.REVOKED}),
    IdCardStatus.PRINTED: frozenset({IdCardStatus.ACTIVE, IdCardStatus.REVOKED}),
    IdCardStatus.ACTIVE: frozenset({IdCardStatus.REVOKED}),
    IdCardStatus.DAMAGED: frozenset({IdCardStatus.REVOKED}),
}
PRINT_EVENT_TYPES = (IdCardEventType.MARKED_PRINTED.value, IdCardEventType.REPRINTED.value)
SET_PRINTED_FROM = frozenset({IdCardStatus.DRAFT, IdCardStatus.DAMAGED})
FORMAT_FOR_OUTPUT: dict[IdCardOutputFormat, PrintFormat] = {
    IdCardOutputFormat.PAPER_PDF: PrintFormat.PDF,
    IdCardOutputFormat.BADGY_XLSX: PrintFormat.BADGY,
}
ACTION_FOR_STATUS: dict[IdCardStatus, str] = {
    IdCardStatus.PRINTED: "Mark printed",
    IdCardStatus.ACTIVE: "Given to sevadar",
    IdCardStatus.REVOKED: "Revoke card",
}
REMOVE_CARDS_FIX = "Remove these cards from your selection."

EVENT_FOR_STATUS: dict[IdCardStatus, IdCardEventType] = {
    IdCardStatus.PRINTED: IdCardEventType.MARKED_PRINTED,
    IdCardStatus.ACTIVE: IdCardEventType.HANDED_OVER,
    IdCardStatus.REVOKED: IdCardEventType.REVOKED,
    IdCardStatus.RETURNED: IdCardEventType.RETURNED,
    IdCardStatus.DAMAGED: IdCardEventType.DAMAGED,
}

# id_card.issue needs a signed-in user; seeds have none, so their ISSUED event is the record.
AUDITED_SOURCES = frozenset({IdCardEventSource.API, IdCardEventSource.UI})
REVOKE_STATUSES = frozenset({IdCardStatus.REVOKED})
# The events that make a replacement card; the new row's copy has no from_status.
CREATING_EVENTS = (IdCardEventType.QR_RESET.value, IdCardEventType.NEW_CARD_ISSUED.value)
RESET_REPRINT_REASONS: dict[str, tuple[ReprintReason, str]] = {
    "CARD_DAMAGED_RETURNED": (ReprintReason.DAMAGED, "Card damaged and returned"),
    "CARD_LOST": (ReprintReason.OTHER, "Card lost"),
}
EVENT_REASON_LIMIT = 500


def action_for_status(to_status: IdCardStatus) -> str:
    return ACTION_FOR_STATUS.get(to_status, "Change card status")


def _status(value: IdCardStatus | str) -> IdCardStatus:
    if isinstance(value, IdCardStatus):
        return value
    return IdCardStatus(value)


@dataclass(frozen=True)
class PrintFacts:
    download_formats: dict[str, PrintFormat]
    printed_sevadars: set[str]
    auto_reprints: dict[str, tuple[ReprintReason, str]]


def _reason_from_creation(
    event_type: str, reason_code: str | None, reason: str | None
) -> tuple[ReprintReason, str] | None:
    typed = (reason or "").strip()
    if event_type == IdCardEventType.QR_RESET.value:
        if reason_code in RESET_REPRINT_REASONS:
            return RESET_REPRINT_REASONS[reason_code]
        return (ReprintReason.OTHER, typed[:EVENT_REASON_LIMIT]) if typed else None
    text_reason = f"New card issued: {typed}" if typed else "New card issued"
    return ReprintReason.OTHER, text_reason[:EVENT_REASON_LIMIT]


def auto_reprint_reasons(
    db: Session, cards: Sequence[IdCard]
) -> dict[str, tuple[ReprintReason, str]]:
    """The reason a card made by a QR reset or Issue new card carries into its first print.

    The caller decides whether that print is a reprint; a card that was printed itself
    gets no automatic reason, so its later prints need one from the operator.
    """
    card_ids = [card.id for card in cards]
    if not card_ids:
        return {}
    printed = set(
        db.exec(
            select(IdCardEvent.id_card_id)
            .where(
                col(IdCardEvent.id_card_id).in_(card_ids),
                col(IdCardEvent.event_type).in_(PRINT_EVENT_TYPES),
            )
            .distinct()
            .limit(len(card_ids))
        ).all()
    )
    # sqlmodel.select types at most four columns.
    oldest = (
        sa_select(
            IdCardEvent.id_card_id.label("card_id"),
            IdCardEvent.event_type.label("event_type"),
            IdCardEvent.reason_code.label("reason_code"),
            IdCardEvent.reason.label("reason"),
            IdCardEvent.from_status.label("from_status"),
            func.row_number()
            .over(
                partition_by=IdCardEvent.id_card_id,
                order_by=(
                    col(IdCardEvent.occurred_at).asc(),
                    col(IdCardEvent.created_at).asc(),
                    col(IdCardEvent.id).asc(),
                ),
            )
            .label("position"),
        )
        .where(col(IdCardEvent.id_card_id).in_(card_ids))
        .subquery()
    )
    created = db.exec(
        select(oldest.c.card_id, oldest.c.event_type, oldest.c.reason_code, oldest.c.reason)
        .where(
            oldest.c.position == 1,
            oldest.c.event_type.in_(CREATING_EVENTS),
            oldest.c.from_status.is_(None),
        )
        .limit(len(card_ids))
    ).all()
    reasons: dict[str, tuple[ReprintReason, str]] = {}
    for card_id, event_type, reason_code, reason in created:
        found = _reason_from_creation(str(event_type), reason_code, reason)
        if card_id not in printed and found is not None:
            reasons[card_id] = found
    return reasons


def print_facts_for(db: Session, cards: Sequence[IdCard]) -> PrintFacts:
    """Batched form of _downloaded_format and _previous_print: two queries for any page."""
    if not cards:
        return PrintFacts({}, set(), {})
    card_ids = [card.id for card in cards]
    sevadar_ids = list({card.sevadar_id for card in cards})
    # A download counts until a print event on the card is at or after it.
    counted = (
        select(IdCardEvent.id)
        .where(
            IdCardEvent.id_card_id == IdCardBatchItem.card_id,
            col(IdCardEvent.event_type).in_(PRINT_EVENT_TYPES),
            col(IdCardEvent.occurred_at) >= col(IdCardBatchItem.created_at),
        )
        .exists()
    )
    newest = (
        select(
            IdCardBatchItem.card_id.label("card_id"),
            IdCardBatch.output_format.label("output_format"),
            func.row_number()
            .over(
                partition_by=IdCardBatchItem.card_id,
                order_by=(
                    col(IdCardBatchItem.created_at).desc(),
                    col(IdCardBatchItem.id).desc(),
                ),
            )
            .label("position"),
        )
        .join(IdCardBatch, col(IdCardBatchItem.batch_id) == col(IdCardBatch.id))
        .where(col(IdCardBatchItem.card_id).in_(card_ids), ~counted)
        .subquery()
    )
    downloads = db.exec(
        select(newest.c.card_id, newest.c.output_format)
        .where(newest.c.position == 1)
        .limit(len(card_ids))
    ).all()
    formats = {
        card_id: FORMAT_FOR_OUTPUT[IdCardOutputFormat(output_format)]
        for card_id, output_format in downloads
    }
    printed = db.exec(
        select(IdCard.sevadar_id)
        .join(IdCardEvent, col(IdCardEvent.id_card_id) == col(IdCard.id))
        .where(
            col(IdCard.sevadar_id).in_(sevadar_ids),
            col(IdCardEvent.event_type).in_(PRINT_EVENT_TYPES),
        )
        .distinct()
        .limit(len(sevadar_ids))
    ).all()
    return PrintFacts(formats, set(printed), auto_reprint_reasons(db, cards))


def _to_read(
    db: Session,
    card: IdCard,
    *,
    first_name: str | None = None,
    last_name: str | None = None,
    simsv1_sevadar_id: int | None = None,
    card_id: str | None = None,
    sevadar_human_ref: str | None = None,
    photo_file_id: str | None = None,
    photo_variant: str = "profile",
    print_facts: PrintFacts | None = None,
) -> IdCardRead:
    if first_name is None:
        row = db.execute(
            text(
                "SELECT m.first_name, m.last_name, sd.simsv1_sevadar_id, "
                "sd.card_id, sd.photo_file_id "
                "FROM sevadar sd JOIN sangat m ON m.id = sd.sangat_id "
                "WHERE sd.id = :sid"
            ),
            {"sid": card.sevadar_id},
        ).first()
        if row:
            first_name, last_name, simsv1_sevadar_id, card_id, photo_file_id = row
    if sevadar_human_ref is None:
        sevadar_human_ref = current_human_references(
            db,
            entity_type="sevadar",
            entity_uuids=[card.sevadar_id],
        ).get(card.sevadar_id)
    if print_facts is None:
        print_facts = print_facts_for(db, [card])
    live = _status(card.status) in LIVE_ID_CARD_STATUSES
    printed_before = card.sevadar_id in print_facts.printed_sevadars
    auto_reprint = print_facts.auto_reprints.get(card.id) if live and printed_before else None
    buttons = card_buttons(db, card, CardSubject(first_name, last_name, card_id))
    reinstate_blocked = issue_blocked = None
    if buttons is not None:
        if buttons.reinstate is not None:
            reinstate_blocked = refusal(
                REINSTATE_ACTION, buttons.reinstate.reason, buttons.reinstate.fix
            )
        if buttons.issue_new is not None:
            issue_blocked = refusal(
                ISSUE_NEW_ACTION, buttons.issue_new.reason, buttons.issue_new.fix
            )
    return IdCardRead(
        id=card.id,
        centre_id=card.centre_id,
        sevadar_id=card.sevadar_id,
        sevadar_human_ref=sevadar_human_ref,
        card_id=card_id,
        status=_status(card.status),
        issued_at=card.issued_at,
        qr_credential_id=card.qr_credential_id,
        replaced_by_id=card.replaced_by_id,
        replaces_id=card.replaces_id,
        handed_over_at=card.handed_over_at,
        handed_to=card.handed_to,
        handover_details=card.handover_details,
        comments=card.comments,
        sevadar_first_name=first_name,
        sevadar_last_name=last_name,
        simsv1_sevadar_id=simsv1_sevadar_id,
        photo_url=_photo_url(photo_file_id, photo_variant),
        can_reinstate=buttons is not None and buttons.reinstate is None,
        can_issue_new=buttons is not None and buttons.issue_new is None,
        reinstate_blocked_reason=reinstate_blocked,
        issue_new_blocked_reason=issue_blocked,
        download_format=print_facts.download_formats.get(card.id) if live else None,
        printed_before=printed_before,
        auto_reprint_reason=auto_reprint[1] if auto_reprint else None,
    )


def _event_read(event: IdCardEvent) -> IdCardEventRead:
    event_type = event.event_type
    if not isinstance(event_type, IdCardEventType):
        event_type = IdCardEventType(event_type)
    source = event.source
    if not isinstance(source, IdCardEventSource):
        source = IdCardEventSource(source)
    return IdCardEventRead(
        id=event.id,
        id_card_id=event.id_card_id,
        event_type=event_type,
        actor_user_id=event.actor_user_id,
        source=source,
        reason=event.reason,
        occurred_at=event.occurred_at,
        evidence_ref=event.evidence_ref,
    )


def _append_event(
    db: Session,
    *,
    card: IdCard,
    event_type: IdCardEventType,
    actor_id: str | None,
    source: IdCardEventSource,
    reason: str | None = None,
    reason_code: str | None = None,
    from_status: str | None = None,
    print_format: PrintFormat | None = None,
    same_qr_code: bool | None = None,
    qr_credential_id: str | None = None,
) -> IdCardEvent:
    # Every field is set here: the table is append-only, so a later change would be an UPDATE.
    event = IdCardEvent(
        id_card_id=card.id,
        centre_id=card.centre_id,
        event_type=event_type,
        actor_user_id=actor_id,
        source=source,
        reason=reason,
        reason_code=reason_code,
        from_status=from_status,
        print_format=print_format.value if print_format is not None else None,
        same_qr_code=same_qr_code,
        qr_credential_id=qr_credential_id,
        occurred_at=utc_now(),
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(event)
    return event


def _initial_qr_credential_id(db: Session, *, sevadar_id: str) -> str | None:
    credential = db.exec(
        select(QrCredential)
        .where(
            QrCredential.sevadar_id == sevadar_id,
            QrCredential.status == QrCredentialStatus.ACTIVE,
            col(QrCredential.kind).in_([QrCredentialKind.OPAQUE, QrCredentialKind.LEGACY]),
        )
        .order_by(col(QrCredential.issued_at).desc())
        .limit(1)
    ).first()
    return credential.id if credential is not None else None


def create_initial_card(
    db: Session,
    *,
    sevadar: Sevadar,
    centre_id: str,
    actor_id: str,
    source: IdCardEventSource,
) -> IdCard:
    """Create the DRAFT card row that every profile holds from the moment it has a card ID."""
    if sevadar.card_id is None:
        raise ValueError("The sevadar has no card ID, so a card row cannot be created")
    card = IdCard(
        centre_id=centre_id,
        sevadar_id=sevadar.id,
        status=IdCardStatus.DRAFT,
        issued_at=utc_now(),
        qr_credential_id=_initial_qr_credential_id(db, sevadar_id=sevadar.id),
        active_key=sevadar.id,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(card)
    db.flush()
    _append_event(
        db,
        card=card,
        event_type=IdCardEventType.ISSUED,
        actor_id=actor_id,
        source=source,
    )
    if source in AUDITED_SOURCES:
        audit_service.record_registered(
            db,
            action="id_card.issue",
            entity_type="id_card",
            entity_id=card.id,
            actor_id=actor_id,
            centre_id=centre_id,
            field="status",
            old_value=None,
            new_value=IdCardStatus.DRAFT.value,
        )
    return card


def start_replacement_card(
    db: Session, *, old: IdCard, qr_credential_id: str | None, actor_id: str
) -> IdCard:
    """Add the Not printed row that follows `old` and link the two rows."""
    new = IdCard(
        centre_id=old.centre_id,
        sevadar_id=old.sevadar_id,
        status=IdCardStatus.DRAFT,
        issued_at=utc_now(),
        qr_credential_id=qr_credential_id,
        replaces_id=old.id,
        active_key=old.sevadar_id,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(new)
    db.flush()
    old.replaced_by_id = new.id
    db.add(old)
    return new


def _locked_card(db: Session, card_id: str, *, action: str) -> IdCard:
    card = db.exec(select(IdCard).where(IdCard.id == card_id).with_for_update()).first()
    if card is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=refusal(
                action, "this ID card no longer exists", "Refresh the page, then try again."
            ),
        )
    return card


def card_subject(db: Session, sevadar_id: str) -> CardSubject:
    row = db.execute(
        text(
            "SELECT m.first_name, m.last_name, sd.card_id "
            "FROM sevadar sd JOIN sangat m ON m.id = sd.sangat_id WHERE sd.id = :sid"
        ),
        {"sid": sevadar_id},
    ).first()
    if row is None:
        return CardSubject(None, None, None)
    return CardSubject(row[0], row[1], row[2])


def _unprocessable(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail)


@dataclass(frozen=True)
class _PreviousPrint:
    qr_credential_id: str | None


def _previous_print(db: Session, *, sevadar_id: str) -> _PreviousPrint | None:
    """The sevadar's newest print on any card row; v1 imports carry no QR, so use the row's."""
    row = db.exec(
        select(IdCardEvent.qr_credential_id, IdCard.qr_credential_id)
        .join(IdCard, col(IdCard.id) == col(IdCardEvent.id_card_id))
        .where(
            IdCard.sevadar_id == sevadar_id,
            col(IdCardEvent.event_type).in_(PRINT_EVENT_TYPES),
        )
        .order_by(col(IdCardEvent.occurred_at).desc(), col(IdCardEvent.id).desc())
        .limit(1)
    ).first()
    if row is None:
        return None
    event_qr, card_qr = row
    return _PreviousPrint(qr_credential_id=event_qr or card_qr)


def _last_card_print_at(db: Session, *, card_id: str) -> datetime | None:
    return db.exec(
        select(IdCardEvent.occurred_at)
        .where(
            IdCardEvent.id_card_id == card_id,
            col(IdCardEvent.event_type).in_(PRINT_EVENT_TYPES),
        )
        .order_by(col(IdCardEvent.occurred_at).desc())
        .limit(1)
    ).first()


def _downloaded_format(db: Session, *, card_id: str) -> PrintFormat | None:
    """Format of the card's newest download not yet counted by a print mark."""
    query = (
        select(IdCardBatch.output_format)
        .join(IdCardBatchItem, col(IdCardBatchItem.batch_id) == col(IdCardBatch.id))
        .where(IdCardBatchItem.card_id == card_id)
    )
    since = _last_card_print_at(db, card_id=card_id)
    if since is not None:
        query = query.where(col(IdCardBatchItem.created_at) > since)
    output_format = db.exec(
        query.order_by(
            col(IdCardBatchItem.created_at).desc(), col(IdCardBatchItem.id).desc()
        ).limit(1)
    ).first()
    if output_format is None:
        return None
    return FORMAT_FOR_OUTPUT[IdCardOutputFormat(output_format)]


def _print_format(
    db: Session, *, card_id: str, requested: PrintFormat | None, subject: CardSubject
) -> PrintFormat:
    detected = _downloaded_format(db, card_id=card_id)
    if detected is not None:
        return detected
    if requested is not None:
        return requested
    raise CardProblem(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        subject=subject,
        reason=f"SIMS does not know whether {subject.card} was printed as PDF or for Badgy",
        fix="Choose PDF, Badgy or Not known, then try again.",
        short="print format not known",
        bulk_fix="Choose PDF, Badgy or Not known for these cards.",
    )


def _reprint_reason(body: IdCardTransition, subject: CardSubject) -> tuple[str, str]:
    if body.reprint_reason_code is None:
        raise CardProblem(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            subject=subject,
            reason=f"{subject.card} was printed before, so this is a reprint and needs a reason",
            fix="Choose Damaged or Other, then try again.",
            short="reprint needs a reason",
            bulk_fix="Choose Damaged or Other as the reprint reason.",
        )
    if body.reprint_reason_code == ReprintReason.DAMAGED:
        return ReprintReason.DAMAGED.value, "Damaged"
    text_reason = (body.reprint_reason or "").strip()
    if not text_reason:
        raise CardProblem(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            subject=subject,
            reason="the reprint reason is Other but no reason was typed",
            fix="Type the reason, then try again.",
            short="reprint reason Other has no typed reason",
            bulk_fix="Type the reprint reason.",
        )
    return ReprintReason.OTHER.value, text_reason


def _same_qr_code(previous: _PreviousPrint | None, current: str | None) -> bool | None:
    if previous is None or previous.qr_credential_id is None or current is None:
        return None
    return previous.qr_credential_id == current


def sevadar_active_problem(
    db: Session, sevadar_id: str, subject: CardSubject
) -> CardProblem | None:
    """Why Mark printed is refused for this sevadar's status, the same rule printing uses."""
    row = db.exec(
        select(Sangat.status, Sevadar.status)
        .join(Sangat, col(Sangat.id) == col(Sevadar.sangat_id))
        .where(Sevadar.id == sevadar_id)
    ).first()
    member, sevadar = (row[0], row[1]) if row else (None, None)
    return active_problem(
        subject,
        member.value if member is not None else None,
        sevadar.value if sevadar is not None else None,
    )


@dataclass(frozen=True)
class _PrintPlan:
    old_status: IdCardStatus
    print_format: PrintFormat
    previous: _PreviousPrint | None
    event_type: IdCardEventType
    reason_code: str | None
    reason: str | None


def _print_plan(db: Session, *, card: IdCard, body: IdCardTransition) -> _PrintPlan:
    """Check that the card can be marked printed; raises CardProblem and writes nothing."""
    old_status = _status(card.status)
    subject = card_subject(db, card.sevadar_id)
    if old_status not in LIVE_ID_CARD_STATUSES:
        label = status_label(old_status.value)
        raise CardProblem(
            status_code=status.HTTP_409_CONFLICT,
            subject=subject,
            reason=f"{subject.card} is {label}, so it is no longer the current card",
            fix=f"Open {subject.possessive} profile and mark the current card, then try again.",
            short=label,
            bulk_fix=REMOVE_CARDS_FIX,
        )
    inactive = sevadar_active_problem(db, card.sevadar_id, subject)
    if inactive is not None:
        raise inactive
    print_format = _print_format(db, card_id=card.id, requested=body.print_format, subject=subject)
    previous = _previous_print(db, sevadar_id=card.sevadar_id)
    reason = (body.reason or "").strip() or None
    if previous is None:
        return _PrintPlan(
            old_status, print_format, None, IdCardEventType.MARKED_PRINTED, None, reason
        )
    auto = auto_reprint_reasons(db, [card]).get(card.id)
    reason_code, reason = (auto[0].value, auto[1]) if auto else _reprint_reason(body, subject)
    return _PrintPlan(
        old_status, print_format, previous, IdCardEventType.REPRINTED, reason_code, reason
    )


def _mark_printed(
    db: Session,
    *,
    card: IdCard,
    body: IdCardTransition,
    actor_id: str,
    source: IdCardEventSource,
) -> None:
    plan = _print_plan(db, card=card, body=body)
    old_status = plan.old_status
    new_status = IdCardStatus.PRINTED if old_status in SET_PRINTED_FROM else old_status
    card.status = new_status
    if body.comments is not None:
        card.comments = body.comments
    card.updated_by = actor_id
    db.add(card)
    _append_event(
        db,
        card=card,
        event_type=plan.event_type,
        actor_id=actor_id,
        source=source,
        reason=plan.reason,
        reason_code=plan.reason_code,
        print_format=plan.print_format,
        same_qr_code=_same_qr_code(plan.previous, card.qr_credential_id),
        qr_credential_id=card.qr_credential_id,
    )
    audit_service.record_registered(
        db,
        action="id_card.transition",
        entity_type="id_card",
        entity_id=card.id,
        actor_id=actor_id,
        centre_id=card.centre_id,
        field="status",
        old_value=old_status.value,
        new_value=new_status.value,
        reason=plan.reason if plan.event_type == IdCardEventType.REPRINTED else None,
    )


def _check_handover(body: IdCardTransition) -> None:
    action = "Given to sevadar"
    if body.handover is None:
        raise _unprocessable(
            refusal(
                action,
                "it is not recorded who received the card",
                "Choose who received the card, then try again.",
            )
        )
    if (
        body.handover.handed_to == IdCardHandoverTo.OTHER
        and not (body.handover.handover_details or "").strip()
    ):
        raise _unprocessable(
            refusal(
                action,
                "the card was given to Other but nobody was named",
                "Type who received the card, then try again.",
            )
        )


def revoke_not_allowed() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=refusal(
            "Revoke card",
            "your role does not allow revoking cards",
            "Ask the system administrator to let your role revoke cards, then try again.",
        ),
    )


def _transition_problem(card: IdCard, body: IdCardTransition, subject: CardSubject) -> None:
    """Raise CardProblem when the card cannot move to the requested status."""
    current = _status(card.status)
    to_status = body.to_status
    if to_status in ALLOWED_TRANSITIONS.get(current, frozenset()):
        return
    label = status_label(current.value)
    if to_status == IdCardStatus.ACTIVE and current == IdCardStatus.DRAFT:
        reason = f"{subject.card} is {label}, and a card must be Printed before it is handed over"
        fix = "Mark the card printed first, then try again."
        bulk_fix = "Mark these cards printed first."
    else:
        reason = (
            f"{subject.card} is {label}, so it cannot be changed to {status_label(to_status.value)}"
        )
        fix = f"Open {subject.possessive} profile to see the current card, then try again."
        bulk_fix = REMOVE_CARDS_FIX
    raise CardProblem(
        status_code=status.HTTP_409_CONFLICT,
        subject=subject,
        reason=reason,
        fix=fix,
        short=label,
        bulk_fix=bulk_fix,
    )


def _check_status_body(body: IdCardTransition, *, allow_revoke: bool) -> None:
    to_status = body.to_status
    if to_status in REVOKE_STATUSES and not allow_revoke:
        raise revoke_not_allowed()
    if to_status in REVOKE_STATUSES and not (body.reason or "").strip():
        raise _unprocessable(
            refusal(
                "Revoke card",
                "no reason was typed",
                "Type the reason for revoking the card, then try again.",
            )
        )
    if to_status == IdCardStatus.ACTIVE:
        _check_handover(body)


def _change_status(
    db: Session,
    *,
    card: IdCard,
    body: IdCardTransition,
    actor_id: str,
    allow_revoke: bool,
    source: IdCardEventSource,
) -> None:
    _transition_problem(card, body, card_subject(db, card.sevadar_id))
    _check_status_body(body, allow_revoke=allow_revoke)
    old_status = _status(card.status)
    to_status = body.to_status
    if to_status == IdCardStatus.ACTIVE and body.handover is not None:
        card.handed_to = body.handover.handed_to
        card.handover_details = body.handover.handover_details
        card.handed_over_at = utc_now()
    card.status = to_status
    if body.comments is not None:
        card.comments = body.comments
    card.active_key = card.sevadar_id if to_status in LIVE_ID_CARD_STATUSES else None
    card.updated_by = actor_id
    db.add(card)
    _append_event(
        db,
        card=card,
        event_type=EVENT_FOR_STATUS.get(to_status, IdCardEventType.COMMENT),
        actor_id=actor_id,
        source=source,
        reason=body.reason,
        from_status=old_status.value if to_status in REVOKE_STATUSES else None,
    )
    if to_status in REVOKE_STATUSES:
        try:
            revoke_qr_credentials(
                db,
                sevadar_id=card.sevadar_id,
                actor_id=actor_id,
                reason="card_retired",
            )
        except QrCredentialNotFound:
            pass
    audit_service.record_registered(
        db,
        action="id_card.revoke" if to_status in REVOKE_STATUSES else "id_card.transition",
        entity_type="id_card",
        entity_id=card.id,
        actor_id=actor_id,
        centre_id=card.centre_id,
        field="status",
        old_value=old_status.value,
        new_value=to_status.value,
        reason=body.reason if to_status in REVOKE_STATUSES else None,
    )


def transition_id_card(
    db: Session,
    *,
    card_id: str,
    body: IdCardTransition,
    actor_id: str,
    allow_revoke: bool,
    source: IdCardEventSource = IdCardEventSource.API,
    commit: bool = True,
) -> IdCardDetail:
    action = action_for_status(body.to_status)
    card = _locked_card(db, card_id, action=action)
    try:
        if body.to_status == IdCardStatus.PRINTED:
            _mark_printed(db, card=card, body=body, actor_id=actor_id, source=source)
        else:
            _change_status(
                db,
                card=card,
                body=body,
                actor_id=actor_id,
                allow_revoke=allow_revoke,
                source=source,
            )
    except CardProblem as problem:
        raise HTTPException(
            status_code=problem.status_code, detail=problem.single_text(action)
        ) from problem
    if commit:
        db.commit()
    else:
        db.flush()
    return get_id_card_detail(db, card.id)


def _bulk_problems(db: Session, cards: list[IdCard], body: IdCardTransition) -> list[CardProblem]:
    """Check every selected card before any write, so one refusal can list them all."""
    problems: list[CardProblem] = []
    for card in cards:
        try:
            if body.to_status == IdCardStatus.PRINTED:
                _print_plan(db, card=card, body=body)
            else:
                _transition_problem(card, body, card_subject(db, card.sevadar_id))
        except CardProblem as problem:
            problems.append(problem)
    return problems


def _lock_selected_cards(db: Session, card_ids: list[str], *, action: str) -> list[IdCard]:
    found = db.exec(
        select(IdCard).where(col(IdCard.id).in_(card_ids)).with_for_update().limit(len(card_ids))
    ).all()
    by_id = {card.id: card for card in found}
    if len(by_id) != len(card_ids):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=refusal(
                action,
                "this ID card no longer exists"
                if len(card_ids) == 1
                else "one of the selected cards no longer exists",
                "Refresh the page, then try again.",
            ),
        )
    return [by_id[card_id] for card_id in card_ids]


def _check_bulk(
    db: Session, card_ids: list[str], body: IdCardTransition, *, allow_revoke: bool
) -> None:
    action = action_for_status(body.to_status)
    cards = _lock_selected_cards(db, card_ids, action=action)
    problems = _bulk_problems(db, cards, body)
    if problems and len(card_ids) == 1:
        problem = problems[0]
        raise HTTPException(status_code=problem.status_code, detail=problem.single_text(action))
    if problems:
        code = (
            status.HTTP_409_CONFLICT
            if any(p.status_code == status.HTTP_409_CONFLICT for p in problems)
            else status.HTTP_422_UNPROCESSABLE_CONTENT
        )
        raise HTTPException(status_code=code, detail=problems_text(action, problems, len(card_ids)))
    if body.to_status != IdCardStatus.PRINTED:
        _check_status_body(body, allow_revoke=allow_revoke)


def bulk_transition_id_cards(
    db: Session,
    *,
    card_ids: list[str],
    body: IdCardTransition,
    actor_id: str,
    allow_revoke: bool,
    source: IdCardEventSource = IdCardEventSource.API,
) -> list[IdCardDetail]:
    unique_ids = list(dict.fromkeys(card_ids))
    if not unique_ids:
        raise _unprocessable(
            refusal(
                action_for_status(body.to_status),
                "no cards are selected",
                "Select at least one card, then try again.",
            )
        )
    details: list[IdCardDetail] = []
    try:
        _check_bulk(db, unique_ids, body, allow_revoke=allow_revoke)
        for card_id in unique_ids:
            details.append(
                transition_id_card(
                    db,
                    card_id=card_id,
                    body=body,
                    actor_id=actor_id,
                    allow_revoke=allow_revoke,
                    source=source,
                    commit=False,
                )
            )
        db.commit()
    except Exception:
        db.rollback()
        raise
    return details


def get_id_card_detail(db: Session, card_id: str) -> IdCardDetail:
    card = db.get(IdCard, card_id)
    if card is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The ID card cannot be shown because it no longer exists. Refresh the page.",
        )
    base = _to_read(db, card)
    events = db.exec(
        select(IdCardEvent)
        .where(IdCardEvent.id_card_id == card_id)
        .order_by(
            col(IdCardEvent.occurred_at).desc(),
            col(IdCardEvent.id).desc(),
        )
        .limit(100)
    ).all()
    return IdCardDetail(**base.model_dump(), events=[_event_read(e) for e in events])


_NEWEST_CARD_WHERE = (
    "c.id = (SELECT c2.id FROM id_card c2 WHERE c2.sevadar_id = c.sevadar_id "
    "ORDER BY (c2.active_key IS NOT NULL) DESC, c2.issued_at DESC, "
    "c2.created_at DESC, c2.id DESC LIMIT 1)"
)


def card_status_where(
    statuses: Sequence[str] | None,
    *,
    active_sevadars_only: bool,
    one_row_per_sevadar: bool = False,
) -> tuple[list[str], dict[str, str]]:
    """Card-status and Active-sevadar filters shared by the card list and its CSV export.

    Expects the query to alias ``id_card`` as ``c`` and ``sevadar`` as ``sd``.
    """
    where: list[str] = []
    params: dict[str, str] = {}
    unique = list(dict.fromkeys(statuses or []))
    if unique:
        keys = [f"card_status{i}" for i in range(len(unique))]
        where.append("c.status IN (" + ", ".join(f":{key}" for key in keys) + ")")
        params.update(zip(keys, unique, strict=True))
    if active_sevadars_only:
        where.append("sd.status = :active_sevadar")
        params["active_sevadar"] = SevadarStatus.ACTIVE.value
    if one_row_per_sevadar and not unique:
        where.append(_NEWEST_CARD_WHERE)
    return where, params


def _list_where(
    db: Session,
    *,
    allowed_centres: set[str] | None,
    centre_id: str | None,
    sevadar_id: str | None,
    statuses: list[IdCardStatus] | None,
    active_sevadars_only: bool,
    q: str | None,
) -> tuple[list[str], dict] | None:
    """WHERE clauses and parameters, or None when the caller may see no centre."""
    params: dict = {}
    where: list[str] = []
    if centre_id:
        where.append("c.centre_id = :centre_id")
        params["centre_id"] = centre_id
    elif allowed_centres is not None:
        if not allowed_centres:
            return None
        placeholders = ", ".join(f":c{i}" for i, _ in enumerate(allowed_centres))
        where.append(f"c.centre_id IN ({placeholders})")
        for i, cid in enumerate(allowed_centres):
            params[f"c{i}"] = cid
    if sevadar_id:
        where.append("c.sevadar_id = :sevadar_id")
        params["sevadar_id"] = sevadar_id
    status_where, status_params = card_status_where(
        [value.value for value in statuses or []],
        active_sevadars_only=active_sevadars_only,
        one_row_per_sevadar=sevadar_id is None,
    )
    where.extend(status_where)
    params.update(status_params)
    if q:
        human_card_code = concat_expr(["'IDC-'", "alias.external_id"], db)
        where.append(
            "(m.first_name LIKE :q OR m.last_name LIKE :q "
            f"OR {cast_text_expr('sd.simsv1_sevadar_id', db)} LIKE :q "
            "OR sd.card_id LIKE :q "
            "OR EXISTS ("
            "SELECT 1 FROM external_identifier_alias alias "
            "WHERE alias.entity_type = 'sevadar' "
            "AND alias.entity_uuid = c.sevadar_id "
            "AND alias.identifier_type = 'HUMAN_REF' "
            "AND alias.valid_from <= CURRENT_TIMESTAMP "
            "AND (alias.valid_to IS NULL OR alias.valid_to > CURRENT_TIMESTAMP) "
            f"AND {human_card_code} LIKE :q))"
        )
        params["q"] = f"%{q.strip()}%"
    return where, params


def list_id_cards(
    db: Session,
    *,
    allowed_centres: set[str] | None,
    centre_id: str | None = None,
    sevadar_id: str | None = None,
    statuses: list[IdCardStatus] | None = None,
    active_sevadars_only: bool = True,
    q: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> IdCardListResponse:
    filters = _list_where(
        db,
        allowed_centres=allowed_centres,
        centre_id=centre_id,
        sevadar_id=sevadar_id,
        statuses=statuses,
        active_sevadars_only=active_sevadars_only,
        q=q,
    )
    if filters is None:
        return IdCardListResponse(total=0, items=[])
    where, params = filters
    params.update({"lim": limit, "off": offset})

    # National scope with no filters leaves ``where`` empty; omit the clause.
    where_sql = ("WHERE " + " AND ".join(where)) if where else ""
    total = db.execute(
        text(
            "SELECT COUNT(*) FROM id_card c "
            "JOIN sevadar sd ON sd.id = c.sevadar_id "
            "JOIN sangat m ON m.id = sd.sangat_id "
            f"{where_sql}"
        ),
        params,
    ).scalar_one()
    rows = db.execute(
        text(
            "SELECT c.id, sd.id, m.first_name, m.last_name, sd.simsv1_sevadar_id, "
            "sd.card_id, sd.photo_file_id "
            "FROM id_card c "
            "JOIN sevadar sd ON sd.id = c.sevadar_id "
            "JOIN sangat m ON m.id = sd.sangat_id "
            f"{where_sql} "
            "ORDER BY c.issued_at DESC, c.id "
            "LIMIT :lim OFFSET :off"
        ),
        params,
    ).all()
    items: list[IdCardRead] = []
    sevadar_refs = current_human_references(
        db,
        entity_type="sevadar",
        entity_uuids=[row[1] for row in rows],
    )
    cards = {
        card.id: card
        for card in db.exec(
            select(IdCard).where(col(IdCard.id).in_([row[0] for row in rows])).limit(len(rows))
        ).all()
    }
    facts = print_facts_for(db, list(cards.values()))
    for row in rows:
        card = cards.get(row[0])
        if card is None:
            continue
        items.append(
            _to_read(
                db,
                card,
                first_name=row[2],
                last_name=row[3],
                simsv1_sevadar_id=row[4],
                card_id=row[5],
                photo_file_id=row[6],
                photo_variant="thumbnail",
                sevadar_human_ref=sevadar_refs.get(row[1]),
                print_facts=facts,
            )
        )
    return IdCardListResponse(total=int(total), items=items)
