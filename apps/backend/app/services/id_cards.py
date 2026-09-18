"""ID-card register service — issue, transition, list (Plan 08 Package 2a)."""

from __future__ import annotations

import re

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from app.core.sql import cast_text_expr, concat_expr
from app.core.time import utc_now
from app.models.centre import Centre
from app.models.id_card import (
    LIVE_ID_CARD_STATUSES,
    IdCard,
    IdCardCreate,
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
from app.models.identifier_alias import ExternalIdentifierAlias, IdentifierType
from app.models.sevadar import Sevadar
from app.services import audit_service
from app.services.files import photo_url as _photo_url
from app.services.identifiers import (
    SIMSV1_STATE_PREFIXES,
    allocate_human_reference_for_request,
    current_human_references,
    database_centre_id,
    database_centre_state,
    format_simsv1_card_id,
    parse_human_reference,
)
from app.services.qr_credentials import (
    QrCredentialNotFound,
    active_opaque_qr_credential,
    issue_qr_credential,
    revoke_qr_credentials,
)

ALLOWED_TRANSITIONS: dict[IdCardStatus, frozenset[IdCardStatus]] = {
    IdCardStatus.DRAFT: frozenset({IdCardStatus.READY, IdCardStatus.VOID}),
    IdCardStatus.READY: frozenset({IdCardStatus.PRINTED, IdCardStatus.DRAFT, IdCardStatus.VOID}),
    IdCardStatus.PRINTED: frozenset(
        {
            IdCardStatus.DISTRIBUTION_PENDING,
            IdCardStatus.PRINT_FAILED,
            IdCardStatus.VOID,
        }
    ),
    IdCardStatus.PRINT_FAILED: frozenset(
        {IdCardStatus.READY, IdCardStatus.PRINTED, IdCardStatus.VOID}
    ),
    IdCardStatus.DISTRIBUTION_PENDING: frozenset(
        {IdCardStatus.ACTIVE, IdCardStatus.RETURNED, IdCardStatus.VOID}
    ),
    IdCardStatus.ACTIVE: frozenset(
        {
            IdCardStatus.REVOKED,
            IdCardStatus.DAMAGED,
            IdCardStatus.RETURNED,
        }
    ),
    IdCardStatus.DAMAGED: frozenset({IdCardStatus.REVOKED, IdCardStatus.VOID}),
    IdCardStatus.RETURNED: frozenset({IdCardStatus.VOID, IdCardStatus.REVOKED}),
    IdCardStatus.REVOKED: frozenset(),
    IdCardStatus.REPLACED: frozenset(),
    IdCardStatus.VOID: frozenset(),
}
_LEGACY_UUID_CARD_CODE = re.compile(r"^IDC-[0-9a-f]{12}(?:-[0-9a-f]{12})?$", re.IGNORECASE)

EVENT_FOR_STATUS: dict[IdCardStatus, IdCardEventType] = {
    IdCardStatus.READY: IdCardEventType.MARKED_READY,
    IdCardStatus.PRINTED: IdCardEventType.MARKED_PRINTED,
    IdCardStatus.PRINT_FAILED: IdCardEventType.PRINT_FAILED,
    IdCardStatus.DISTRIBUTION_PENDING: IdCardEventType.DISTRIBUTION_STARTED,
    IdCardStatus.ACTIVE: IdCardEventType.HANDED_OVER,
    IdCardStatus.REVOKED: IdCardEventType.REVOKED,
    IdCardStatus.VOID: IdCardEventType.VOIDED,
    IdCardStatus.RETURNED: IdCardEventType.RETURNED,
    IdCardStatus.DAMAGED: IdCardEventType.DAMAGED,
    IdCardStatus.REPLACED: IdCardEventType.REPLACED,
}

REVOKE_STATUSES = frozenset({IdCardStatus.REVOKED, IdCardStatus.VOID, IdCardStatus.REPLACED})
QR_RETIRE_STATUSES = frozenset(
    {
        IdCardStatus.REVOKED,
        IdCardStatus.VOID,
        IdCardStatus.REPLACED,
        IdCardStatus.RETURNED,
        IdCardStatus.PRINT_FAILED,
    }
)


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
    if human_reference:
        return f"IDC-{human_reference}"
    if simsv1_sevadar_id is not None:
        return f"IDC-{simsv1_sevadar_id}"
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


def _resolve_card_code(db: Session, *, sevadar: Sevadar, centre_id: str) -> str:
    alias = db.exec(
        select(ExternalIdentifierAlias).where(
            ExternalIdentifierAlias.entity_type == "sevadar",
            ExternalIdentifierAlias.entity_uuid == sevadar.id,
            ExternalIdentifierAlias.identifier_type == IdentifierType.CARD_NUMBER,
            ExternalIdentifierAlias.site_scope == centre_id,
            ExternalIdentifierAlias.active_key.is_not(None),
            ExternalIdentifierAlias.valid_from <= utc_now(),
            (ExternalIdentifierAlias.valid_to.is_(None))
            | (ExternalIdentifierAlias.valid_to > utc_now()),
        )
    ).first()
    if alias is not None and alias.external_id:
        return str(alias.external_id)

    database_centre = db.get(Centre, database_centre_id(db))
    if database_centre is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Database centre is not configured.",
        )
    state = database_centre_state(db)
    if sevadar.simsv1_sevadar_id is not None:
        card_code = format_simsv1_card_id(state, sevadar.simsv1_sevadar_id)
        if card_code is not None:
            return card_code

    human_ref = current_human_references(db, entity_type="sevadar", entity_uuids=[sevadar.id]).get(
        sevadar.id
    )
    if human_ref:
        _, _, sequence = parse_human_reference(
            human_ref,
            expected_entity_prefix="SVD",
            expected_centre_code=str(database_centre.code).upper(),
        )
        return f"{SIMSV1_STATE_PREFIXES[state]}{sequence:06d}"
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="Sevadar has no deterministic card identity.",
    )


def _require_available_card_code(db: Session, *, centre_id: str, card_code: str) -> None:
    del centre_id
    conflict = db.exec(select(IdCard).where(IdCard.card_code == card_code)).first()
    if conflict is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Card code already exists.",
        )


def _require_no_live_card(db: Session, sevadar_id: str) -> None:
    existing = db.exec(
        select(IdCard).where(IdCard.active_key == sevadar_id).with_for_update()
    ).first()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Sevadar already has a live ID card.",
        )


def issue_id_card(
    db: Session,
    *,
    body: IdCardCreate,
    actor_id: str,
    source: IdCardEventSource = IdCardEventSource.API,
    commit: bool = True,
) -> IdCardDetail:
    if body.initial_status not in {IdCardStatus.DRAFT, IdCardStatus.READY}:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="initial_status must be DRAFT or READY.",
        )
    sevadar = db.get(Sevadar, body.sevadar_id)
    if sevadar is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")

    centre_row = db.execute(
        text("SELECT centre_id, status FROM sangat WHERE id = :sid"),
        {"sid": sevadar.sangat_id},
    ).first()
    if centre_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sangat person not found")
    if centre_row[1] != "ACTIVE" or sevadar.status.value != "Active":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Only active sevadars may have ID cards"
        )
    centre_id = centre_row[0]
    _require_no_live_card(db, sevadar.id)
    allocate_human_reference_for_request(
        db,
        entity_type="sevadar",
        entity_uuid=sevadar.id,
        centre_id=centre_id,
        writer_id=f"id-card:{actor_id}",
        created_by=actor_id,
    )
    card_code = _resolve_card_code(db, sevadar=sevadar, centre_id=centre_id)
    _require_available_card_code(db, centre_id=centre_id, card_code=card_code)

    qr_credential_id = body.qr_credential_id or None
    if qr_credential_id is None:
        active = active_opaque_qr_credential(
            db,
            sevadar_id=sevadar.id,
            centre_id=centre_id,
        )
        if active is None:
            issued = issue_qr_credential(
                db,
                sevadar_id=sevadar.id,
                centre_id=centre_id,
                actor_id=actor_id,
            )
            qr_credential_id = issued.credential.id
        else:
            qr_credential_id = active.id

    if qr_credential_id:
        qr = db.execute(
            text(
                "SELECT id, sevadar_id, centre_id, status, expires_at, kind "
                "FROM qr_credential WHERE id = :id"
            ),
            {"id": qr_credential_id},
        ).first()
        if qr is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="QR credential not found"
            )
        if qr[1] != sevadar.id or qr[2] != centre_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="QR credential must belong to the same sevadar and centre.",
            )
        if qr[3] != "ACTIVE" or (qr[4] is not None and qr[4] <= utc_now()):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="QR credential must be active and unexpired.",
            )
        if qr[5] != "OPAQUE":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Physical ID cards require an opaque QR credential.",
            )

    now = utc_now()
    card = IdCard(
        centre_id=centre_id,
        sevadar_id=sevadar.id,
        card_code=card_code,
        status=body.initial_status,
        issued_at=now,
        qr_credential_id=qr_credential_id,
        comments=body.comments,
        active_key=sevadar.id,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(card)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Sevadar already has a live ID card.",
        ) from exc
    _append_event(
        db,
        card=card,
        event_type=IdCardEventType.ISSUED,
        actor_id=actor_id,
        source=source,
        reason=None,
    )
    if body.initial_status == IdCardStatus.READY:
        _append_event(
            db,
            card=card,
            event_type=IdCardEventType.MARKED_READY,
            actor_id=actor_id,
            source=source,
        )
    audit_service.record_registered(
        db,
        action="id_card.issue",
        entity_type="id_card",
        entity_id=card.id,
        actor_id=actor_id,
        centre_id=centre_id,
        field="status",
        old_value=None,
        new_value=_status(card.status).value,
    )
    if commit:
        db.commit()
        db.refresh(card)
    else:
        db.flush()
        db.refresh(card)
    return get_id_card_detail(db, card.id)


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
        to_status
        in {
            IdCardStatus.REVOKED,
            IdCardStatus.VOID,
            IdCardStatus.DAMAGED,
            IdCardStatus.RETURNED,
            IdCardStatus.PRINT_FAILED,
        }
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


def replace_id_card(
    db: Session,
    *,
    card_id: str,
    actor_id: str,
    comments: str | None = None,
    source: IdCardEventSource = IdCardEventSource.API,
) -> IdCardDetail:
    """Retire the live card as REPLACED and issue a successor."""
    old = db.exec(select(IdCard).where(IdCard.id == card_id).with_for_update()).first()
    if old is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="ID card not found")
    if _status(old.status) not in LIVE_ID_CARD_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only a live ID card can be replaced.",
        )
    sevadar = db.get(Sevadar, old.sevadar_id)
    if sevadar is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sevadar not found")
    card_code = _resolve_card_code(db, sevadar=sevadar, centre_id=old.centre_id)
    _require_available_card_code(db, centre_id=old.centre_id, card_code=card_code)
    # Clear live key so issue can proceed.
    old.active_key = None
    old.status = IdCardStatus.REPLACED
    old.updated_by = actor_id
    db.add(old)
    _append_event(
        db,
        card=old,
        event_type=IdCardEventType.REPLACED,
        actor_id=actor_id,
        source=source,
        reason="replaced",
    )
    db.flush()
    issued_qr = issue_qr_credential(
        db,
        sevadar_id=old.sevadar_id,
        centre_id=old.centre_id,
        actor_id=actor_id,
    )
    new_detail = issue_id_card(
        db,
        body=IdCardCreate(
            sevadar_id=old.sevadar_id,
            comments=comments,
            qr_credential_id=issued_qr.credential.id,
            initial_status=IdCardStatus.DRAFT,
        ),
        actor_id=actor_id,
        source=source,
        commit=False,
    )
    new_card = db.get(IdCard, new_detail.id)
    assert new_card is not None
    new_card.replaces_id = old.id
    old.replaced_by_id = new_card.id
    db.add(new_card)
    db.add(old)
    audit_service.record_registered(
        db,
        action="id_card.revoke",
        entity_type="id_card",
        entity_id=old.id,
        actor_id=actor_id,
        centre_id=old.centre_id,
        field="replaced_by_id",
        old_value=None,
        new_value=new_card.id,
    )
    db.commit()
    return get_id_card_detail(db, new_card.id)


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

    where_sql = " AND ".join(where)
    total = db.execute(
        text(
            "SELECT COUNT(*) FROM id_card c "
            "JOIN sevadar sd ON sd.id = c.sevadar_id "
            "JOIN sangat m ON m.id = sd.sangat_id "
            f"WHERE {where_sql}"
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
            f"WHERE {where_sql} "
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
