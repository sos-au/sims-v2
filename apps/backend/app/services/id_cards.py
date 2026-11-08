"""ID-card register service — issue, transition, list (Plan 08 Package 2a)."""

from __future__ import annotations

import re

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlmodel import Session, col, select

from app.core.sql import cast_text_expr, concat_expr
from app.core.time import utc_now
from app.models.id_card import (
    LIVE_ID_CARD_STATUSES,
    IdCard,
    IdCardDetail,
    IdCardEvent,
    IdCardEventRead,
    IdCardEventSource,
    IdCardEventType,
    IdCardHandoverTo,
    IdCardListResponse,
    IdCardRead,
    IdCardStatus,
    IdCardTransition,
)
from app.models.qr_credential import QrCredential, QrCredentialKind, QrCredentialStatus
from app.models.sevadar import Sevadar
from app.services import audit_service
from app.services.files import photo_url as _photo_url
from app.services.identifiers import current_human_references
from app.services.qr_credentials import (
    QrCredentialNotFound,
    revoke_qr_credentials,
)

ALLOWED_TRANSITIONS: dict[IdCardStatus, frozenset[IdCardStatus]] = {
    IdCardStatus.DRAFT: frozenset({IdCardStatus.PRINTED, IdCardStatus.REVOKED}),
    IdCardStatus.PRINTED: frozenset(
        {IdCardStatus.ACTIVE, IdCardStatus.DAMAGED, IdCardStatus.REVOKED}
    ),
    IdCardStatus.ACTIVE: frozenset(
        {IdCardStatus.DAMAGED, IdCardStatus.RETURNED, IdCardStatus.REVOKED}
    ),
    IdCardStatus.DAMAGED: frozenset({IdCardStatus.REVOKED}),
    IdCardStatus.RETURNED: frozenset({IdCardStatus.REVOKED}),
    IdCardStatus.REVOKED: frozenset(),
}
_LEGACY_UUID_CARD_CODE = re.compile(r"^IDC-[0-9a-f]{12}(?:-[0-9a-f]{12})?$", re.IGNORECASE)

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
QR_RETIRE_STATUSES = frozenset({IdCardStatus.REVOKED, IdCardStatus.RETURNED})


def _status(value: IdCardStatus | str) -> IdCardStatus:
    if isinstance(value, IdCardStatus):
        return value
    return IdCardStatus(value)


def display_card_code(
    card_code: str,
    *,
    human_reference: str | None = None,
    simsv1_sevadar_id: int | None = None,
) -> str:
    if not _LEGACY_UUID_CARD_CODE.fullmatch(card_code):
        return card_code
    if simsv1_sevadar_id is not None:
        return f"IDC-{simsv1_sevadar_id}"
    if human_reference:
        return f"IDC-{human_reference}"
    return "IDC-INTERNAL"


def _to_read(
    db: Session,
    card: IdCard,
    *,
    first_name: str | None = None,
    last_name: str | None = None,
    simsv1_sevadar_id: int | None = None,
    simsv1_card_id: str | None = None,
    sevadar_human_ref: str | None = None,
    photo_file_id: str | None = None,
    photo_variant: str = "profile",
) -> IdCardRead:
    if first_name is None:
        row = db.execute(
            text(
                "SELECT m.first_name, m.last_name, sd.simsv1_sevadar_id, "
                "sd.simsv1_card_id, sd.photo_file_id "
                "FROM sevadar sd JOIN sangat m ON m.id = sd.sangat_id "
                "WHERE sd.id = :sid"
            ),
            {"sid": card.sevadar_id},
        ).first()
        if row:
            first_name, last_name, simsv1_sevadar_id, simsv1_card_id, photo_file_id = row
    if sevadar_human_ref is None:
        sevadar_human_ref = current_human_references(
            db,
            entity_type="sevadar",
            entity_uuids=[card.sevadar_id],
        ).get(card.sevadar_id)
    return IdCardRead(
        id=card.id,
        centre_id=card.centre_id,
        sevadar_id=card.sevadar_id,
        sevadar_human_ref=sevadar_human_ref,
        card_code=display_card_code(
            card.card_code,
            human_reference=sevadar_human_ref,
            simsv1_sevadar_id=simsv1_sevadar_id,
        ),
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
        simsv1_card_id=simsv1_card_id,
        photo_url=_photo_url(photo_file_id, photo_variant),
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
) -> IdCardEvent:
    event = IdCardEvent(
        id_card_id=card.id,
        centre_id=card.centre_id,
        event_type=event_type,
        actor_user_id=actor_id,
        source=source,
        reason=reason,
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
        card_code=sevadar.card_id,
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
    card = db.exec(select(IdCard).where(IdCard.id == card_id).with_for_update()).first()
    if card is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="ID card not found")
    to_status = body.to_status
    current = _status(card.status)
    allowed = ALLOWED_TRANSITIONS.get(current, frozenset())
    if to_status not in allowed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot transition from {current.value} to {to_status.value}.",
        )
    if to_status in REVOKE_STATUSES and not allow_revoke:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="id_cards.revoke is required for this transition.",
        )
    if (
        to_status in {IdCardStatus.REVOKED, IdCardStatus.DAMAGED, IdCardStatus.RETURNED}
        and not (body.reason or "").strip()
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="reason is required for this transition.",
        )
    if to_status == IdCardStatus.ACTIVE:
        if body.handover is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="handover is required when activating a card.",
            )
        card.handed_to = body.handover.handed_to
        card.handover_details = body.handover.handover_details
        card.handed_over_at = utc_now()
        if (
            body.handover.handed_to == IdCardHandoverTo.OTHER
            and not (body.handover.handover_details or "").strip()
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="handover_details required when handed_to is OTHER.",
            )

    old_status = current
    card.status = to_status
    if body.comments is not None:
        card.comments = body.comments
    if to_status in LIVE_ID_CARD_STATUSES:
        card.active_key = card.sevadar_id
    else:
        card.active_key = None
    card.updated_by = actor_id
    db.add(card)

    event_type = EVENT_FOR_STATUS.get(to_status, IdCardEventType.COMMENT)
    _append_event(
        db,
        card=card,
        event_type=event_type,
        actor_id=actor_id,
        source=source,
        reason=body.reason,
    )
    if to_status in QR_RETIRE_STATUSES:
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
    )
    if commit:
        db.commit()
    else:
        db.flush()
    return get_id_card_detail(db, card.id)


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
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Select at least one ID card.",
        )
    details: list[IdCardDetail] = []
    try:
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
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="ID card not found")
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


def list_id_cards(
    db: Session,
    *,
    allowed_centres: set[str] | None,
    centre_id: str | None = None,
    sevadar_id: str | None = None,
    status_filter: IdCardStatus | None = None,
    q: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> IdCardListResponse:
    params: dict = {"lim": limit, "off": offset}
    where: list[str] = []
    if centre_id:
        where.append("c.centre_id = :centre_id")
        params["centre_id"] = centre_id
    elif allowed_centres is not None:
        if not allowed_centres:
            return IdCardListResponse(total=0, items=[])
        placeholders = ", ".join(f":c{i}" for i, _ in enumerate(allowed_centres))
        where.append(f"c.centre_id IN ({placeholders})")
        for i, cid in enumerate(allowed_centres):
            params[f"c{i}"] = cid
    if sevadar_id:
        where.append("c.sevadar_id = :sevadar_id")
        params["sevadar_id"] = sevadar_id
    if status_filter:
        where.append("c.status = :status")
        params["status"] = status_filter.value
    if q:
        human_card_code = concat_expr(["'IDC-'", "alias.external_id"], db)
        simsv1_card_code = concat_expr(["'IDC-'", cast_text_expr("sd.simsv1_sevadar_id", db)], db)
        where.append(
            "(c.card_code LIKE :q OR m.first_name LIKE :q OR m.last_name LIKE :q "
            f"OR {cast_text_expr('sd.simsv1_sevadar_id', db)} LIKE :q "
            "OR sd.simsv1_card_id LIKE :q "
            f"OR {simsv1_card_code} LIKE :q OR EXISTS ("
            "SELECT 1 FROM external_identifier_alias alias "
            "WHERE alias.entity_type = 'sevadar' "
            "AND alias.entity_uuid = c.sevadar_id "
            "AND alias.identifier_type = 'HUMAN_REF' "
            "AND alias.valid_from <= CURRENT_TIMESTAMP "
            "AND (alias.valid_to IS NULL OR alias.valid_to > CURRENT_TIMESTAMP) "
            f"AND {human_card_code} LIKE :q))"
        )
        params["q"] = f"%{q.strip()}%"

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
            "sd.simsv1_card_id, sd.photo_file_id "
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
    for row in rows:
        card = db.get(IdCard, row[0])
        if card is None:
            continue
        items.append(
            _to_read(
                db,
                card,
                first_name=row[2],
                last_name=row[3],
                simsv1_sevadar_id=row[4],
                simsv1_card_id=row[5],
                photo_file_id=row[6],
                photo_variant="thumbnail",
                sevadar_human_ref=sevadar_refs.get(row[1]),
            )
        )
    return IdCardListResponse(total=int(total), items=items)
