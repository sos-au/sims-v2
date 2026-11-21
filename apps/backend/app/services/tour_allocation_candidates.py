"""Route verified, currently willing SIMS sevadars to exactly one tour.

The source is the upstream form slug, not the locally editable name of a
centre or the parent of a satellite (Darwin's parent need not be Melbourne).
Legacy IDs are never allocation identities; matching belongs to the sync.
"""

from dataclasses import dataclass
from typing import Literal

from sqlalchemy import and_, case, false, func, literal, or_
from sqlalchemy import select as sa_select
from sqlalchemy.sql.elements import ColumnElement
from sqlmodel import Session, col, select

from app.core.config import settings
from app.models.centre import AustralianState, Centre
from app.models.sangat import Sangat, SangatStatus
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.tour_eoi import TourEoiMatchStatus, TourEoiSubmission
from app.services.centre_codes import APPROVED_CENTRE_CODES

Destination = Literal["melbourne", "sydney", "perth"]
_MELBOURNE_SOURCES = frozenset({"melbourne", "adelaide", "tasmania", "darwin"})


def source_destination(location_slug: str | None) -> Destination | None:
    if not location_slug:
        return None  # Old, not-yet-resynced rows have no authoritative source.
    if location_slug in _MELBOURNE_SOURCES:
        return "melbourne"
    return "perth" if location_slug == "perth" else "sydney"


def destination_filter(slug: ColumnElement, destination: Destination) -> ColumnElement[bool]:
    """SQL equivalent of source_destination; unknown non-empty sources route to Sydney."""
    if destination == "melbourne":
        return slug.in_(_MELBOURNE_SOURCES)
    if destination == "perth":
        return slug == "perth"
    return and_(slug != "", slug.not_in(_MELBOURNE_SOURCES | {"perth"}))


def current_source_filter() -> ColumnElement[bool]:
    """A retained/removed/remapped source is not authoritative for allocations."""
    pairs = dict(settings.tour_eoi_location_centres)
    if not pairs:
        return false()
    sub = TourEoiSubmission
    configured_code = case(pairs, value=col(sub.location_slug))
    actual_code = (
        sa_select(col(Centre.code))
        .where(col(Centre.id) == col(sub.centre_id), col(Centre.is_active).is_(True))
        .correlate(sub)
        .scalar_subquery()
    )
    current = and_(col(sub.snapshot_present).is_(True), actual_code == configured_code)
    return (
        current
        if settings.TOUR_EOI_INCLUDE_GUESTS
        else and_(current, col(sub.identity_mode) == "verified")
    )


def host_centre(db: Session, destination: Destination) -> Centre | None:
    """Resolve the actual event host, not another member of its candidate pool."""
    code = dict(settings.tour_eoi_location_centres).get(
        destination, APPROVED_CENTRE_CODES[destination.title()]
    )
    return db.exec(
        select(Centre).where(Centre.code == code, col(Centre.is_active).is_(True))
    ).one_or_none()


def _home_scope(location: ColumnElement, mapped: ColumnElement) -> ColumnElement[bool]:
    """Shared by sync matching, manual guest search, and allocation eligibility."""
    return or_(
        col(Centre.id) == mapped,
        (location == "tasmania")
        & or_(
            col(Centre.state) == AustralianState.TAS, col(Centre.code).in_(("HBA", "LST", "TAS"))
        ),
        (location == "sydney-regional")
        & or_(
            col(Centre.state) == AustralianState.NSW,
            col(Centre.code).in_(("BER", "COF", "GRI", "NEW")),
        ),
    )


def matching_home_centre_ids(db: Session, location_slug: str, mapped_centre_id: str) -> set[str]:
    """Tasmania and regional Sydney each draw from several SIMS home centres."""
    if location_slug not in {"tasmania", "sydney-regional"}:
        return {mapped_centre_id}
    return set(
        db.exec(
            select(Centre.id).where(_home_scope(literal(location_slug), literal(mapped_centre_id)))
        ).all()
    )


@dataclass(frozen=True)
class AllocationCandidate:
    sevadar_id: str
    submission_id: str
    display_name: str
    source_centre_id: str
    source_centre_name: str
    availability: str
    unavailable_dates: list[str] | None
    external_reference_id: str


def candidates(
    db: Session, destination: Destination, *, sevadar_id: str | None = None
) -> list[AllocationCandidate]:
    """The same selection is used to populate the board and validate a write.

    Resolve duplicate submissions *before* testing availability and access:
    a newer No or revoked EOI must never resurrect an older Yes. Rank by
    original submission time, matching the EOI page, with deterministic ties.
    """
    sub = TourEoiSubmission
    latest = (
        sa_select(
            col(sub.id).label("submission_id"),
            col(Sevadar.id).label("sevadar_id"),
            col(Centre.id).label("source_centre_id"),
            col(Centre.name).label("source_centre_name"),
            col(Sangat.first_name),
            col(Sangat.last_name),
            col(sub.external_reference_id),
            col(sub.initials),
            col(sub.location_slug),
            col(sub.match_status),
            col(sub.access_active),
            col(sub.availability),
            col(sub.unavailable_dates),
            func.row_number()
            .over(
                partition_by=col(Sevadar.id),
                order_by=(
                    col(sub.remote_submitted_at).desc(),
                    col(sub.remote_updated_at).desc(),
                    col(sub.remote_id),
                    col(sub.id),
                ),
            )
            .label("position"),
        )
        .select_from(sub)
        .join(Sevadar, col(Sevadar.id) == col(sub.sevadar_id))
        .join(Sangat, col(Sangat.id) == col(Sevadar.sangat_id))
        .join(Centre, col(Centre.id) == col(Sangat.centre_id))
        .where(
            current_source_filter(),
            col(Sevadar.status) == SevadarStatus.ACTIVE,
            col(Sangat.status) == SangatStatus.ACTIVE,
            col(Centre.is_active).is_(True),
            _home_scope(col(sub.location_slug), col(sub.centre_id)),
        )
    )
    if sevadar_id is not None:
        latest = latest.where(col(Sevadar.id) == sevadar_id)
    ranked = latest.subquery()
    rows = db.execute(
        sa_select(ranked)
        .where(
            ranked.c.position == 1,
            ranked.c.match_status == TourEoiMatchStatus.MATCHED.value,
            ranked.c.access_active.is_(True),
            ranked.c.availability.in_(("yes", "partial")),
            destination_filter(ranked.c.location_slug, destination),
        )
        .order_by(
            func.lower(ranked.c.first_name), func.lower(ranked.c.last_name), ranked.c.sevadar_id
        )
    ).mappings()
    return [
        AllocationCandidate(
            sevadar_id=row["sevadar_id"],
            submission_id=row["submission_id"],
            display_name=" ".join(filter(None, (row["first_name"], row["last_name"])))
            or row["initials"],
            source_centre_id=row["source_centre_id"],
            source_centre_name=row["source_centre_name"],
            availability=row["availability"],
            unavailable_dates=row["unavailable_dates"],
            external_reference_id=row["external_reference_id"],
        )
        for row in rows
    ]
