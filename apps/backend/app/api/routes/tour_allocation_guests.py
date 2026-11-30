"""Manual guest EOI reconciliation; the review queue never infers an identity."""

import hashlib
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import and_, func, or_, update
from sqlalchemy import select as sa_select
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, col

from app.api.deps import CurrentAccess, CurrentUser, SessionDep
from app.api.routes.tour_allocation import require_national_tour_planner
from app.core import file_lock
from app.core.config import Settings
from app.core.time import utc_now
from app.models.centre import Centre
from app.models.sangat import Sangat, SangatStatus
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.tour_allocation import TourAllocationContact
from app.models.tour_eoi import TourEoiMatchStatus, TourEoiSubmission
from app.services import audit_service, tour_allocation, tour_eoi_sync
from app.services.auth import EffectiveAccess
from app.services.tour_allocation_candidates import (
    Destination,
    active_linked_profile_home_ids,
    current_source_filter,
    destination_filter,
    matching_home_centre_ids,
    source_labels,
    unique_host_centre_code,
)
from app.services.tour_eoi_settings import effective_settings

router = APIRouter(
    prefix="/tour-eoi/allocation/{destination}/guests",
    tags=["tour-eoi"],
    dependencies=[Depends(require_national_tour_planner)],
)


class ReviewedGuest(BaseModel):
    id: str
    guest_name: str | None
    source_location: str
    source_centre_name: str
    is_linked: bool = False
    sevadar_id: str | None
    display_name: str | None
    revision: str


class GuestPage(BaseModel):
    total: int
    items: list[ReviewedGuest]


class GuestPerson(BaseModel):
    sevadar_id: str
    display_name: str
    source_centre_name: str
    legacy_sevadar_id: int | None


class ReviewGuest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: str = Field(min_length=64, max_length=64)
    sevadar_id: str | None = Field(max_length=36)


def _revision(row: TourEoiSubmission) -> str:
    evidence = [
        row.id,
        row.guest_match_version,
        row.centre_id,
        row.location_slug,
        row.sevadar_id,
        row.match_status,
        row.guest_name,
        row.remote_updated_at.isoformat(),
        row.updated_at.isoformat(),
    ]
    return hashlib.sha256(json.dumps(evidence, ensure_ascii=True).encode()).hexdigest()


def _guest_query(destination: Destination, config: Settings):
    sub = TourEoiSubmission
    current_profile = and_(
        col(Sevadar.status) == SevadarStatus.ACTIVE,
        col(Sangat.status) == SangatStatus.ACTIVE,
        col(Sangat.centre_id).in_(active_linked_profile_home_ids(destination, config)),
    )
    return (
        sa_select(
            sub,
            col(Centre.name),
            col(Sangat.first_name),
            col(Sangat.last_name),
            col(Sangat.centre_id),
            current_profile,
        )
        .join(Centre, col(Centre.id) == col(sub.centre_id))
        .outerjoin(Sevadar, col(Sevadar.id) == col(sub.sevadar_id))
        .outerjoin(Sangat, col(Sangat.id) == col(Sevadar.sangat_id))
        .where(
            sub.identity_mode == "guest",
            col(sub.access_active).is_(True),
            col(Centre.is_active).is_(True),
            current_source_filter(config),
            destination_filter(col(sub.location_slug), destination),
            # Contact-confirmed guests are managed by the planner reconciliation flow.
            # Do not advertise them as unmatched or allow this legacy editor to overwrite one.
            ~sa_select(col(TourAllocationContact.id))
            .where(
                col(TourAllocationContact.submission_id) == col(sub.id),
                col(TourAllocationContact.confirmed_sevadar_id).is_not(None),
            )
            .exists(),
        )
    )


def _guest_read(result, labels: dict[str, str], access: EffectiveAccess) -> ReviewedGuest:
    row, centre, first, last, home, current_profile = result
    readable = home is not None and "sevadar.read" in access.permissions_for(home)
    return ReviewedGuest(
        id=row.id,
        guest_name=row.guest_name,
        source_location=row.location_slug,
        source_centre_name=labels.get(row.location_slug, centre),
        is_linked=row.sevadar_id is not None,
        # Retain a readable old link for explicit undo, but not its out-of-scope name.
        sevadar_id=row.sevadar_id if readable else None,
        display_name=(" ".join(filter(None, (first, last))) or None)
        if current_profile and readable
        else None,
        revision=_revision(row),
    )


def _guest_result(
    db: Session, destination: Destination, guest_id: str, config: Settings, *, lock: bool = False
):
    query = _guest_query(destination, config).where(TourEoiSubmission.id == guest_id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    result = db.execute(query).first()
    if result is None:
        raise HTTPException(404, "Guest EOI not found in this tour.")
    return result


def _guest(
    db: Session, destination: Destination, guest_id: str, config: Settings, *, lock: bool = False
) -> TourEoiSubmission:
    return _guest_result(db, destination, guest_id, config, lock=lock)[0]


@router.get("", response_model=GuestPage)
def list_guests(
    db: SessionDep,
    destination: Destination,
    access: CurrentAccess,
    status: Literal["matched", "unmatched", "all"] = "unmatched",
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> GuestPage:
    config = effective_settings(db)
    query = _guest_query(destination, config)
    if status == "matched":
        query = query.where(col(TourEoiSubmission.sevadar_id).is_not(None))
    elif status == "unmatched":
        query = query.where(col(TourEoiSubmission.sevadar_id).is_(None))
    total = db.execute(sa_select(func.count()).select_from(query.subquery())).scalar_one()
    items = db.execute(
        query.order_by(TourEoiSubmission.guest_name, TourEoiSubmission.id)
        .offset(offset)
        .limit(limit)
    ).all()
    labels = source_labels(config)
    return GuestPage(total=total, items=[_guest_read(result, labels, access) for result in items])


@router.get("/{guest_id}", response_model=ReviewedGuest)
def get_guest_for_review(
    db: SessionDep, destination: Destination, guest_id: str, access: CurrentAccess
) -> ReviewedGuest:
    """Open one source-scoped guest for review without paging through the setup queue."""
    config = effective_settings(db)
    return _guest_read(
        _guest_result(db, destination, guest_id, config), source_labels(config), access
    )


def _people(
    db: Session,
    row: TourEoiSubmission,
    destination: Destination,
    config: Settings,
    access: EffectiveAccess,
):
    assert row.location_slug
    homes = matching_home_centre_ids(db, row.location_slug, row.centre_id, config)
    host_code = unique_host_centre_code(destination, config)
    # The mirror's storage centre need not be the actual event host. Only add
    # the active, unambiguous host resolved for this guest's destination.
    if host_code:
        host_id = db.scalar(
            sa_select(col(Centre.id)).where(
                col(Centre.code) == host_code, col(Centre.is_active).is_(True)
            )
        )
        if host_id:
            homes.add(host_id)
    readable = {cid for cid in homes if "sevadar.read" in access.permissions_for(cid)}
    return (
        sa_select(
            col(Sevadar.id),
            col(Sangat.first_name),
            col(Sangat.last_name),
            col(Centre.name),
            col(Sevadar.simsv1_sevadar_id),
        )
        .select_from(Sevadar)
        .join(Sangat, col(Sangat.id) == col(Sevadar.sangat_id))
        .join(Centre, col(Centre.id) == col(Sangat.centre_id))
        .where(
            col(Centre.id).in_(readable),
            col(Centre.is_active).is_(True),
            col(Sevadar.status) == SevadarStatus.ACTIVE,
            col(Sangat.status) == SangatStatus.ACTIVE,
        )
    )


@router.get("/{guest_id}/people", response_model=list[GuestPerson])
def search_guest_people(
    db: SessionDep,
    destination: Destination,
    guest_id: str,
    access: CurrentAccess,
    search: str = Query(min_length=2, max_length=80),
) -> list[GuestPerson]:
    config = effective_settings(db)
    row = _guest(db, destination, guest_id, config)
    term = " ".join(search.split())
    if len(term) < 2:
        raise HTTPException(422, "Enter at least two characters.")
    # No wildcard lookup; literal SQL LIKE metacharacters stay literal.
    name = (
        func.coalesce(col(Sangat.first_name), "") + " " + func.coalesce(col(Sangat.last_name), "")
    )
    predicate = name.icontains(term, autoescape=True)
    if term.isascii() and term.isdigit() and len(term) <= 9:
        predicate = or_(predicate, col(Sevadar.simsv1_sevadar_id) == int(term))
    matches = db.execute(
        _people(db, row, destination, config, access)
        .where(predicate)
        .order_by(name, Sevadar.id)
        .limit(30)
    )
    return [
        GuestPerson(
            sevadar_id=s,
            display_name=" ".join(filter(None, (first, last))),
            source_centre_name=centre,
            legacy_sevadar_id=legacy,
        )
        for s, first, last, centre, legacy in matches
    ]


@router.put("/{guest_id}/match", response_model=ReviewedGuest)
def review_guest(
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    destination: Destination,
    guest_id: str,
    body: ReviewGuest,
) -> ReviewedGuest:
    # The sync itself acquires this cross-process lock. Never overwrite a link
    # while it is replacing the underlying source snapshot.
    handle = file_lock.try_lock(tour_eoi_sync.lock_path())
    if handle is None:
        raise HTTPException(409, "Tour EOIs are being updated. Refresh and try again.")
    try:
        if db.get_bind().dialect.name == "sqlite":
            # SQLite ignores FOR UPDATE; reserve the writer before looking up
            # the source row or the candidate's current centre and status.
            db.execute(
                update(TourEoiSubmission)
                .where(TourEoiSubmission.id == "")
                .values(guest_match_version=col(TourEoiSubmission.guest_match_version))
            )
        config = effective_settings(db)
        linked_result = _guest_result(db, destination, guest_id, config, lock=True)
        row, _, _, _, existing_home, _ = linked_result
        if row.sevadar_id and (
            existing_home is None or "sevadar.read" not in access.permissions_for(existing_home)
        ):
            raise HTTPException(403, "This guest's existing SIMS link is not readable.")
        if _revision(row) != body.revision:
            raise HTTPException(409, "This guest EOI changed. Refresh before reviewing it.")
        before, after = row.sevadar_id, body.sevadar_id
        if after is not None:
            if not db.execute(
                _people(db, row, destination, config, access)
                .where(Sevadar.id == after)
                .with_for_update()
            ).first():
                raise HTTPException(
                    422, "Choose a readable active sevadar from the guest's source or tour host."
                )
            if before != after and (
                db.execute(
                    sa_select(col(TourEoiSubmission.id))
                    .where(
                        TourEoiSubmission.id != row.id,
                        TourEoiSubmission.sevadar_id == after,
                        TourEoiSubmission.match_status == TourEoiMatchStatus.MATCHED.value,
                        col(TourEoiSubmission.access_active).is_(True),
                        current_source_filter(config),
                        destination_filter(col(TourEoiSubmission.location_slug), destination),
                    )
                    .limit(1)
                    .with_for_update()
                ).first()
                or db.execute(
                    sa_select(col(TourAllocationContact.id))
                    .where(
                        col(TourAllocationContact.confirmed_host) == destination,
                        col(TourAllocationContact.confirmed_sevadar_id) == after,
                    )
                    .limit(1)
                    .with_for_update()
                ).first()
            ):
                raise HTTPException(
                    409, "This sevadar is already linked to another EOI in this tour."
                )
        if before != after:
            # A review changes identity on the same EOI, not its place in the plan.
            # Reserve/update any draft pins transactionally or reject a collision;
            # never leave a second slot or silently assign it to a different person.
            tour_allocation.pin_submission(db, row, after)
            changed = db.execute(
                update(TourEoiSubmission)
                .where(
                    col(TourEoiSubmission.id) == row.id,
                    col(TourEoiSubmission.guest_match_version) == row.guest_match_version,
                    col(TourEoiSubmission.updated_at) == row.updated_at,
                )
                .values(
                    sevadar_id=after,
                    match_status=TourEoiMatchStatus.MATCHED.value
                    if after
                    else TourEoiMatchStatus.NOT_FOUND.value,
                    guest_match_version=row.guest_match_version + 1,
                    updated_by=current_user.id,
                    updated_at=utc_now(),
                )
            )
            if changed.rowcount != 1:
                raise HTTPException(409, "This guest EOI changed. Refresh before reviewing it.")
            audit_service.record_registered(
                db,
                action="tour_eoi.guest_review",
                entity_type="tour_eoi_submission",
                entity_id=row.id,
                centre_id=row.centre_id,
                actor_id=current_user.id,
                field="sevadar_id",
                old_value=before,
                new_value=after,
            )
        db.flush()
        response = _guest_read(
            db.execute(
                _guest_query(destination, config)
                .where(TourEoiSubmission.id == guest_id)
                .execution_options(populate_existing=True)
            ).one(),
            source_labels(config),
            access,
        )
        db.commit()
        return response
    except OperationalError as exc:
        db.rollback()
        if getattr(exc.orig, "sqlite_errorname", "").startswith("SQLITE_BUSY") or (
            exc.orig and exc.orig.args and exc.orig.args[0] in (1205, 1213)
        ):
            raise HTTPException(409, "Another change is in progress. Refresh and retry.") from exc
        raise
    except Exception:
        db.rollback()
        raise
    finally:
        file_lock.release(handle)
