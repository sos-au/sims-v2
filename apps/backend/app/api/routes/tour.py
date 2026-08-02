"""Master Tour cycle lifecycle endpoints."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, update
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    allowed_centre_ids,
    assert_centre_access,
    require_permission,
)
from app.core.time import utc_now_naive
from app.models.centre import Centre
from app.models.tour import (
    TourCycle,
    TourCycleAction,
    TourCycleCreate,
    TourCycleRead,
    TourCycleStatus,
    TourCycleTransitionRequest,
    TourEoiBundle,
    TourEoiBundleCreate,
    TourEoiBundleRead,
    TourEoiBundleStatus,
    TourEoiSource,
    TourEoiSourceCreate,
    TourEoiSourceRead,
    TourError,
)
from app.services import audit_service
from app.services.audit_contract import AuditEvent
from app.services.tour_source import (
    MAX_PENDING_GAP_BUNDLES,
    MAX_PENDING_GAP_BYTES,
    PENDING_GAP_TTL_HOURS,
    validate_bundle,
)

router = APIRouter(prefix="/tour", tags=["tour"])


def _api_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _read(cycle: TourCycle) -> TourCycleRead:
    return TourCycleRead(
        id=cycle.id,
        centre_id=cycle.centre_id,
        name=cycle.name,
        cycle_year=cycle.cycle_year,
        eoi_open_at=_api_utc(cycle.eoi_open_at),
        eoi_close_at=_api_utc(cycle.eoi_close_at),
        attendance_cutoff_at=_api_utc(cycle.attendance_cutoff_at),
        status=cycle.status,
        notes=cycle.notes,
    )


def _assert_tour_permission(access: CurrentAccess, centre_id: str, permission: str) -> None:
    assert_centre_access(access, centre_id)
    if permission not in access.permissions_for(centre_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Requires {permission} for this centre",
        )


def _get_cycle(
    db, cycle_id: str, access: CurrentAccess, permission: str = "tour.read"
) -> TourCycle:
    cycle = db.get(TourCycle, cycle_id)
    if cycle is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tour cycle not found")
    _assert_tour_permission(access, cycle.centre_id, permission)
    return cycle


def _source_read(source: TourEoiSource) -> TourEoiSourceRead:
    return TourEoiSourceRead(
        id=source.id,
        cycle_id=source.cycle_id,
        issuer_namespace=source.issuer_namespace,
        form_namespace=source.form_namespace,
        key_id=source.key_id,
        algorithm=source.algorithm,
        canonicalisation_version=source.canonicalisation_version,
        is_active=source.is_active,
        last_staged_sequence=source.last_staged_sequence,
    )


def _bundle_read(bundle: TourEoiBundle) -> TourEoiBundleRead:
    return TourEoiBundleRead(
        id=bundle.id,
        source_id=bundle.source_id,
        bundle_id=bundle.bundle_id,
        source_sequence=bundle.source_sequence,
        key_id=bundle.key_id,
        algorithm=bundle.algorithm,
        canonicalisation_version=bundle.canonicalisation_version,
        row_count=bundle.row_count,
        byte_count=bundle.byte_count,
        payload_sha256=bundle.payload_sha256,
        envelope_sha256=bundle.envelope_sha256,
        status=bundle.status,
        rejection_reason=bundle.rejection_reason,
    )


def _record_bundle(
    db,
    *,
    cycle_id: str,
    source_id: str,
    body: TourEoiBundleCreate,
    public_key: str,
    status_value: TourEoiBundleStatus,
    byte_count: int,
    payload_sha256: str,
    envelope_sha256: str,
    reason: str | None,
    actor_id: str,
) -> TourEoiBundle:
    receipt = TourEoiBundle(
        cycle_id=cycle_id,
        source_id=source_id,
        bundle_id=body.bundle_id,
        source_sequence=body.source_sequence,
        previous_sequence=body.previous_sequence,
        key_id=body.key_id,
        algorithm=body.algorithm,
        canonicalisation_version=body.canonicalisation_version,
        public_key=public_key,
        payload_sha256=payload_sha256,
        envelope_sha256=envelope_sha256,
        signature=body.signature,
        row_count=len(body.responses),
        byte_count=byte_count,
        status=status_value,
        rejection_reason=reason,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(receipt)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.exec(
            select(TourEoiBundle).where(
                TourEoiBundle.source_id == source_id,
                TourEoiBundle.bundle_id == body.bundle_id,
                TourEoiBundle.envelope_sha256 == envelope_sha256,
            )
        ).first()
        if existing is None:
            raise
        return existing
    db.refresh(receipt)
    return receipt


def _expire_gap_receipts(db, source_id: str, actor_id: str) -> None:
    cutoff = utc_now_naive() - timedelta(hours=PENDING_GAP_TTL_HOURS)
    expired = db.execute(
        update(TourEoiBundle)
        .where(
            TourEoiBundle.source_id == source_id,
            TourEoiBundle.status == TourEoiBundleStatus.SEQUENCE_GAP,
            TourEoiBundle.created_at < cutoff,
        )
        .values(
            status=TourEoiBundleStatus.QUARANTINED,
            rejection_reason="sequence gap expired",
            updated_at=utc_now_naive(),
            updated_by=actor_id,
        )
    )
    if expired.rowcount:
        db.commit()


def _check_gap_capacity(
    db, source_id: str, byte_count: int, actor_id: str, exclude_id: str | None = None
) -> bool:
    source_lock = db.execute(
        update(TourEoiSource)
        .where(TourEoiSource.id == source_id)
        .values(updated_at=utc_now_naive(), updated_by=actor_id)
    )
    if source_lock.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Source changed; retry")
    gap_filters = [
        TourEoiBundle.source_id == source_id,
        TourEoiBundle.status == TourEoiBundleStatus.SEQUENCE_GAP,
    ]
    if exclude_id is not None:
        gap_filters.append(TourEoiBundle.id != exclude_id)
    count, total_bytes = db.exec(
        select(
            func.count(TourEoiBundle.id),
            func.coalesce(func.sum(TourEoiBundle.byte_count), 0),
        ).where(*gap_filters)
    ).one()
    if count >= MAX_PENDING_GAP_BUNDLES or total_bytes + byte_count > MAX_PENDING_GAP_BYTES:
        db.rollback()
        return False
    return True


@router.post(
    "/cycles",
    response_model=TourCycleRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("tour.manage"))],
)
def create_cycle(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, body: TourCycleCreate
) -> TourCycleRead:
    _assert_tour_permission(access, body.centre_id, "tour.manage")
    if db.get(Centre, body.centre_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Centre not found")
    existing = db.exec(
        select(TourCycle).where(
            TourCycle.centre_id == body.centre_id,
            TourCycle.cycle_year == body.cycle_year,
        )
    ).first()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A Tour cycle already exists for this centre and year",
        )
    cycle = TourCycle(
        **body.model_dump(),
        status=TourCycleStatus.DRAFT,
        created_by=current_user.id,
        updated_by=current_user.id,
    )
    db.add(cycle)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A Tour cycle already exists for this centre and year",
        ) from exc
    db.refresh(cycle)
    return _read(cycle)


@router.get(
    "/cycles",
    response_model=list[TourCycleRead],
    dependencies=[Depends(require_permission("tour.read"))],
)
def list_cycles(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    centre_id: str | None = Query(default=None),
) -> list[TourCycleRead]:
    if centre_id is not None and "tour.read" not in access.permissions_for(centre_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Requires tour.read for this centre",
        )
    scoped_ids = allowed_centre_ids(access, centre_id)
    if scoped_ids is not None and not scoped_ids:
        return []
    if scoped_ids is not None:
        scoped_ids = [cid for cid in scoped_ids if "tour.read" in access.permissions_for(cid)]
        if not scoped_ids:
            return []
    statement = select(TourCycle).order_by(TourCycle.cycle_year.desc(), TourCycle.name)
    if scoped_ids is not None:
        statement = statement.where(TourCycle.centre_id.in_(scoped_ids))
    return [_read(cycle) for cycle in db.exec(statement).all()]


@router.get(
    "/cycles/{cycle_id}",
    response_model=TourCycleRead,
    dependencies=[Depends(require_permission("tour.read"))],
)
def get_cycle(
    *, db: SessionDep, current_user: CurrentUser, access: CurrentAccess, cycle_id: str
) -> TourCycleRead:
    return _read(_get_cycle(db, cycle_id, access))


@router.post(
    "/cycles/{cycle_id}/transition",
    response_model=TourCycleRead,
    dependencies=[Depends(require_permission("tour.manage"))],
)
def transition_cycle(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    cycle_id: str,
    body: TourCycleTransitionRequest,
) -> TourCycleRead:
    cycle = _get_cycle(db, cycle_id, access, "tour.manage")
    if body.action != TourCycleAction.OPEN or cycle.status != TourCycleStatus.DRAFT:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot apply {body.action.value} to cycle in {cycle.status.value} state",
        )
    previous_status = cycle.status
    next_status = TourCycleStatus.OPEN
    result = db.execute(
        update(TourCycle)
        .where(TourCycle.id == cycle.id, TourCycle.status == previous_status)
        .values(status=next_status, updated_at=utc_now_naive(), updated_by=current_user.id)
    )
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Tour cycle changed; retry"
        )
    audit_service.record_event(
        db,
        AuditEvent(
            entity_type="tour_cycle",
            entity_id=cycle.id,
            action="transition",
            actor_id=current_user.id,
            centre_id=cycle.centre_id,
            field="status",
            old_value=previous_status,
            new_value=next_status,
            reason=body.reason,
        ),
    )
    db.commit()
    db.refresh(cycle)
    return _read(cycle)


@router.post(
    "/cycles/{cycle_id}/sources",
    response_model=TourEoiSourceRead,
    status_code=status.HTTP_201_CREATED,
    responses={
        404: {"model": TourError},
        409: {"model": TourError},
        422: {
            "description": "Validation or domain error",
            "content": {
                "application/json": {
                    "schema": {
                        "anyOf": [
                            {"$ref": "#/components/schemas/TourError"},
                            {"$ref": "#/components/schemas/HTTPValidationError"},
                        ]
                    }
                }
            },
        },
    },
    dependencies=[Depends(require_permission("tour.manage"))],
)
def register_source(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    cycle_id: str,
    body: TourEoiSourceCreate,
) -> TourEoiSourceRead:
    cycle = _get_cycle(db, cycle_id, access, "tour.manage")
    if cycle.status not in {TourCycleStatus.DRAFT, TourCycleStatus.OPEN}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Sources can only be registered before freeze",
        )
    existing = db.exec(
        select(TourEoiSource).where(
            TourEoiSource.cycle_id == cycle.id,
            TourEoiSource.issuer_namespace == body.issuer_namespace,
            TourEoiSource.form_namespace == body.form_namespace,
        )
    ).first()
    if existing is not None:
        if existing.key_id == body.key_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This Tour EOI source key is already registered",
            )
        previous_key = existing.key_id
        rotation = db.execute(
            update(TourEoiSource)
            .where(TourEoiSource.id == existing.id, TourEoiSource.key_id == previous_key)
            .values(
                key_id=body.key_id,
                algorithm=body.algorithm,
                canonicalisation_version=body.canonicalisation_version,
                public_key=body.public_key,
                is_active=True,
                updated_at=utc_now_naive(),
                updated_by=current_user.id,
            )
        )
        if rotation.rowcount != 1:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="Source key changed; retry"
            )
        db.execute(
            update(TourEoiBundle)
            .where(
                TourEoiBundle.source_id == existing.id,
                TourEoiBundle.status == TourEoiBundleStatus.SEQUENCE_GAP,
            )
            .values(
                status=TourEoiBundleStatus.QUARANTINED,
                rejection_reason="source key rotated",
                updated_at=utc_now_naive(),
                updated_by=current_user.id,
            )
        )
        audit_service.record_event(
            db,
            AuditEvent(
                entity_type="tour_eoi_source",
                entity_id=existing.id,
                action="key_rotate",
                actor_id=current_user.id,
                centre_id=cycle.centre_id,
                field="key_id",
                old_value=previous_key,
                new_value=body.key_id,
            ),
        )
        db.commit()
        db.refresh(existing)
        return _source_read(existing)
    source = TourEoiSource(
        **body.model_dump(),
        cycle_id=cycle.id,
        created_by=current_user.id,
        updated_by=current_user.id,
    )
    db.add(source)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This Tour EOI source is already registered",
        ) from exc
    db.refresh(source)
    return _source_read(source)


@router.post(
    "/cycles/{cycle_id}/bundles",
    response_model=TourEoiBundleRead,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        404: {"model": TourError},
        409: {"model": TourError},
        422: {
            "description": "Validation or domain error",
            "content": {
                "application/json": {
                    "schema": {
                        "anyOf": [
                            {"$ref": "#/components/schemas/TourError"},
                            {"$ref": "#/components/schemas/HTTPValidationError"},
                        ]
                    }
                }
            },
        },
    },
    dependencies=[Depends(require_permission("tour.manage"))],
)
def stage_bundle(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    cycle_id: str,
    body: TourEoiBundleCreate,
) -> TourEoiBundleRead:
    cycle = _get_cycle(db, cycle_id, access, "tour.manage")
    if cycle.status not in {TourCycleStatus.DRAFT, TourCycleStatus.OPEN}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Bundles can only be staged before freeze",
        )
    source = db.get(TourEoiSource, body.source_id)
    if source is None or source.cycle_id != cycle.id or not source.is_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Tour EOI source not found"
        )
    _expire_gap_receipts(db, source.id, current_user.id)
    check = validate_bundle(body, source)
    existing = db.exec(
        select(TourEoiBundle).where(
            TourEoiBundle.source_id == source.id,
            TourEoiBundle.bundle_id == body.bundle_id,
        )
    ).all()
    receipt: TourEoiBundle | None = None
    if existing:
        matching = next(
            (item for item in existing if item.envelope_sha256 == check.envelope_sha256),
            None,
        )
        if matching is not None and check.status is not None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={"receipt_id": matching.id, "status": check.status.value},
            )
        if matching is not None:
            if matching.status == TourEoiBundleStatus.CONFLICT:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"receipt_id": matching.id, "status": matching.status.value},
                )
            if (
                matching.status == TourEoiBundleStatus.QUARANTINED
                and matching.rejection_reason == "sequence gap expired"
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"receipt_id": matching.id, "status": matching.status.value},
                )
            if matching.status in {
                TourEoiBundleStatus.SEQUENCE_GAP,
                TourEoiBundleStatus.QUARANTINED,
            }:
                receipt = matching
            else:
                return _bundle_read(matching)
        elif check.status is not None:
            receipt = _record_bundle(
                db,
                cycle_id=cycle.id,
                source_id=source.id,
                body=body,
                public_key=source.public_key,
                status_value=check.status,
                byte_count=check.byte_count,
                payload_sha256=check.payload_sha256,
                envelope_sha256=check.envelope_sha256,
                reason=check.reason,
                actor_id=current_user.id,
            )
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={"receipt_id": receipt.id, "status": receipt.status.value},
            )
        else:
            receipt = _record_bundle(
                db,
                cycle_id=cycle.id,
                source_id=source.id,
                body=body,
                public_key=source.public_key,
                status_value=TourEoiBundleStatus.CONFLICT,
                byte_count=check.byte_count,
                payload_sha256=check.payload_sha256,
                envelope_sha256=check.envelope_sha256,
                reason="bundle id was previously used with different content",
                actor_id=current_user.id,
            )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"receipt_id": receipt.id, "status": receipt.status.value},
            )
    if check.status is not None:
        receipt = _record_bundle(
            db,
            cycle_id=cycle.id,
            source_id=source.id,
            body=body,
            public_key=source.public_key,
            status_value=check.status,
            byte_count=check.byte_count,
            payload_sha256=check.payload_sha256,
            envelope_sha256=check.envelope_sha256,
            reason=check.reason,
            actor_id=current_user.id,
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"receipt_id": receipt.id, "status": receipt.status.value},
        )
    expected_previous = source.last_staged_sequence or None
    expected_sequence = source.last_staged_sequence + 1
    if body.source_sequence != expected_sequence or body.previous_sequence != expected_previous:
        stale = body.source_sequence <= source.last_staged_sequence
        wrong_predecessor = (
            body.source_sequence == expected_sequence
            and body.previous_sequence != expected_previous
        )
        status_value = (
            TourEoiBundleStatus.QUARANTINED
            if stale or wrong_predecessor
            else TourEoiBundleStatus.SEQUENCE_GAP
        )
        reason = (
            "bundle sequence is stale"
            if stale
            else "bundle predecessor does not match source cursor"
            if wrong_predecessor
            else (
                f"expected sequence {expected_sequence} after previous sequence {expected_previous}"
            )
        )
        if receipt is None:
            if status_value == TourEoiBundleStatus.SEQUENCE_GAP:
                if not _check_gap_capacity(db, source.id, check.byte_count, current_user.id):
                    receipt = _record_bundle(
                        db,
                        cycle_id=cycle.id,
                        source_id=source.id,
                        body=body,
                        public_key=source.public_key,
                        status_value=TourEoiBundleStatus.QUARANTINED,
                        byte_count=check.byte_count,
                        payload_sha256=check.payload_sha256,
                        envelope_sha256=check.envelope_sha256,
                        reason="sequence gap capacity reached",
                        actor_id=current_user.id,
                    )
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail={"receipt_id": receipt.id, "status": receipt.status.value},
                    )
            receipt = _record_bundle(
                db,
                cycle_id=cycle.id,
                source_id=source.id,
                body=body,
                public_key=source.public_key,
                status_value=status_value,
                byte_count=check.byte_count,
                payload_sha256=check.payload_sha256,
                envelope_sha256=check.envelope_sha256,
                reason=reason,
                actor_id=current_user.id,
            )
        else:
            if status_value == TourEoiBundleStatus.SEQUENCE_GAP and not _check_gap_capacity(
                db, source.id, check.byte_count, current_user.id, exclude_id=receipt.id
            ):
                receipt.status = TourEoiBundleStatus.QUARANTINED
                receipt.rejection_reason = "sequence gap capacity reached"
                receipt.updated_at = utc_now_naive()
                receipt.updated_by = current_user.id
                db.commit()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"receipt_id": receipt.id, "status": receipt.status.value},
                )
            receipt.status = status_value
            receipt.rejection_reason = reason
            receipt.updated_at = utc_now_naive()
            receipt.updated_by = current_user.id
            db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"receipt_id": receipt.id, "status": receipt.status.value},
        )
    if receipt is None:
        receipt = TourEoiBundle(
            cycle_id=cycle.id,
            source_id=source.id,
            bundle_id=body.bundle_id,
            source_sequence=body.source_sequence,
            previous_sequence=body.previous_sequence,
            key_id=body.key_id,
            algorithm=body.algorithm,
            canonicalisation_version=body.canonicalisation_version,
            public_key=source.public_key,
            payload_sha256=check.payload_sha256,
            envelope_sha256=check.envelope_sha256,
            signature=body.signature,
            row_count=len(body.responses),
            byte_count=check.byte_count,
            status=TourEoiBundleStatus.STAGED,
            created_by=current_user.id,
            updated_by=current_user.id,
        )
        db.add(receipt)
    else:
        receipt.key_id = body.key_id
        receipt.algorithm = body.algorithm
        receipt.canonicalisation_version = body.canonicalisation_version
        receipt.public_key = source.public_key
        receipt.payload_sha256 = check.payload_sha256
        receipt.signature = body.signature
        receipt.row_count = len(body.responses)
        receipt.byte_count = check.byte_count
        receipt.status = TourEoiBundleStatus.STAGED
        receipt.rejection_reason = None
        receipt.updated_at = utc_now_naive()
        receipt.updated_by = current_user.id
    cursor_update = db.execute(
        update(TourEoiSource)
        .where(
            TourEoiSource.id == source.id,
            TourEoiSource.last_staged_sequence == source.last_staged_sequence,
            TourEoiSource.key_id == source.key_id,
        )
        .values(
            last_staged_sequence=body.source_sequence,
            last_staged_hash=check.payload_sha256,
            updated_at=utc_now_naive(),
            updated_by=current_user.id,
        )
    )
    if cursor_update.rowcount != 1:
        db.rollback()
        existing = db.exec(
            select(TourEoiBundle).where(
                TourEoiBundle.source_id == source.id,
                TourEoiBundle.bundle_id == body.bundle_id,
                TourEoiBundle.envelope_sha256 == check.envelope_sha256,
            )
        ).first()
        if existing is not None:
            if existing.status == TourEoiBundleStatus.STAGED:
                return _bundle_read(existing)
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"receipt_id": existing.id, "status": existing.status.value},
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Source cursor changed; retry"
        )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        existing = db.exec(
            select(TourEoiBundle).where(
                TourEoiBundle.source_id == source.id,
                TourEoiBundle.bundle_id == body.bundle_id,
            )
        ).first()
        if existing is not None and existing.envelope_sha256 == check.envelope_sha256:
            if existing.status == TourEoiBundleStatus.STAGED:
                return _bundle_read(existing)
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"receipt_id": existing.id, "status": existing.status.value},
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Bundle staging conflict; retry"
        ) from exc
    db.refresh(receipt)
    return _bundle_read(receipt)
