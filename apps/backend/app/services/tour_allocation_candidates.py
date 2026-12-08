"""Route current, willing EOIs to exactly one tour, with or without a SIMS record.

The source is the upstream form slug, not the locally editable name of a
centre or the parent of a satellite (Darwin's parent need not be Melbourne).
Legacy IDs are never allocation identities; matching belongs to the sync.
"""

from dataclasses import dataclass, replace

from sqlalchemy import and_, case, false, func, literal, or_
from sqlalchemy import select as sa_select
from sqlalchemy.orm import aliased, defer
from sqlalchemy.sql.elements import ColumnElement
from sqlmodel import Session, col, select

from app.core.config import Settings
from app.core.tour_eoi_identity import is_card_reference
from app.models.centre import AustralianState, Centre
from app.models.sangat import Sangat, SangatStatus
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.tour_allocation import TourAllocationContact
from app.models.tour_allocation import TourHost as Destination
from app.models.tour_eoi import TourEoiMatchStatus, TourEoiSubmission
from app.services.centre_codes import APPROVED_CENTRE_CODES
from app.services.tour_allocation_identity import effective_person
from app.services.tour_eoi_settings import effective_settings, location_mapping_settings

_MELBOURNE_SOURCES = frozenset({"melbourne", "adelaide", "tasmania", "darwin"})


def requires_active_eoi_profile(destination: Destination | None) -> bool:
    """Melbourne accepts an existing SIMS match regardless of role or person status."""
    return destination != "melbourne"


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


def current_source_filter(config: Settings) -> ColumnElement[bool]:
    """A retained/removed/remapped source is not authoritative for allocations."""
    pairs = dict(config.tour_eoi_location_centres)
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
        if config.TOUR_EOI_INCLUDE_GUESTS
        else and_(current, col(sub.identity_mode) == "verified")
    )


def _host_code(destination: Destination, config: Settings) -> str:
    return dict(config.tour_eoi_location_centres).get(
        destination, APPROVED_CENTRE_CODES[destination.title()]
    )


HOST_TOURS: tuple[Destination, ...] = ("melbourne", "sydney", "perth")


def unique_host_centre_code(destination: Destination, config: Settings) -> str | None:
    """A centre-scoped grant must never silently authorize two separate tours."""
    code = _host_code(destination, config)
    return (
        code if all(h == destination or _host_code(h, config) != code for h in HOST_TOURS) else None
    )


def host_centre_codes(db: Session) -> set[str]:
    config = location_mapping_settings(db)
    return {code for host in HOST_TOURS if (code := unique_host_centre_code(host, config))}


def host_centre(
    db: Session, destination: Destination, config: Settings | None = None
) -> Centre | None:
    """Resolve the actual event host, not another member of its candidate pool."""
    code = _host_code(destination, config or location_mapping_settings(db))
    return db.exec(
        select(Centre).where(Centre.code == code, col(Centre.is_active).is_(True))
    ).one_or_none()


def _hosted_sources(config: Settings) -> set[str]:
    """Some installations store an interstate form at its tour host, not at its home."""
    pairs = dict(config.tour_eoi_location_centres)
    result = set()
    for source, code in pairs.items():
        dest = source_destination(source)
        if (
            dest
            and source != dest
            and source != "sydney-regional"
            and code != APPROVED_CENTRE_CODES.get(source.replace("-", " ").title())
            and code in {APPROVED_CENTRE_CODES[dest.title()], pairs.get(dest)}
        ):
            result.add(source)
    return result


def source_uses_host(location_slug: str, config: Settings) -> bool:
    return location_slug in _hosted_sources(config)


def source_labels(config: Settings) -> dict[str, str]:
    """Overrides for rows whose mirror centre is not their displayed form source."""
    return {
        slug: slug.replace("-", " ").title()
        for slug in _hosted_sources(config) | {"tasmania", "sydney-regional"}
    }


def _home_scope(
    location: ColumnElement, mapped: ColumnElement, config: Settings
) -> ColumnElement[bool]:
    """Shared by sync matching, manual guest search, and allocation eligibility."""
    hosted = _hosted_sources(config)
    at_mapped_centre = col(Centre.id) == mapped
    normal = or_(
        at_mapped_centre,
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
    if not hosted:
        return normal
    # A host-local ID/initials collision is not evidence for an interstate form.
    # Unknown hosted sources have no inferred home and remain EOI-only.
    homes = {
        slug: code
        for slug in hosted
        if (code := APPROVED_CENTRE_CODES.get(slug.replace("-", " ").title()))
    }
    actual_home = col(Centre.code) == case(homes, value=location) if homes else false()
    return and_(
        or_(location.not_in(hosted), ~at_mapped_centre),
        or_(normal, actual_home),
    )


def matching_home_centre_ids(
    db: Session, location_slug: str, mapped_centre_id: str, config: Settings | None = None
) -> set[str]:
    """Tasmania and regional Sydney each draw from several SIMS home centres."""
    config = config or effective_settings(db)
    if location_slug not in {"tasmania", "sydney-regional"} and not source_uses_host(
        location_slug, config
    ):
        return {mapped_centre_id}
    return set(
        db.exec(
            select(Centre.id).where(
                _home_scope(literal(location_slug), literal(mapped_centre_id), config)
            )
        ).all()
    )


def _linked_profile_scope(destination: Destination, config: Settings) -> ColumnElement[bool]:
    """Automatic identities stay source-local. A manually confirmed guest can use the host."""
    sub = TourEoiSubmission
    source = _home_scope(col(sub.location_slug), col(sub.centre_id), config)
    host_code = unique_host_centre_code(destination, config)
    if not host_code:
        return source
    return or_(
        source,
        and_(
            sub.identity_mode == "guest",
            sub.match_status == "MATCHED",
            sub.guest_match_version > 0,
            destination_filter(col(sub.location_slug), destination),
            Centre.code == host_code,
        ),
    )


def active_linked_profile_home_ids(destination: Destination, config: Settings):
    """Active homes of a specific link; correlate only the outer submission."""
    sub = TourEoiSubmission
    return (
        sa_select(col(Centre.id))
        .where(
            col(Centre.is_active).is_(True),
            _linked_profile_scope(destination, config),
        )
        .correlate(sub)
    )


@dataclass(frozen=True)
class AllocationCandidate:
    sevadar_id: str | None
    submission_id: str
    display_name: str
    source_centre_id: str
    source_centre_name: str
    availability: str
    unavailable_dates: list[str] | None
    external_reference_id: str
    identity_mode: str
    source_location_slug: str | None = None


def _unlinked_candidates(
    db: Session,
    destination: Destination,
    submission_id: str | None,
    sevadar_id: str | None,
    config: Settings,
    labels: dict[str, str],
) -> list[AllocationCandidate]:
    """The form, not a fabricated or numerically matched SIMS identity, is the evidence.

    For verified interstate volunteers, take the latest response for their source-local
    reference, considering even unavailable, revoked, subsequently matched or uncertain
    rows. Guest names are not identifiers: two identically named guests stay separate.
    """
    sub = TourEoiSubmission
    ranked = (
        sa_select(
            col(sub.id).label("id"),
            col(sub.identity_mode),
            col(sub.guest_name),
            col(sub.sevadar_id),
            col(sub.match_status),
            col(sub.centre_id),
            col(sub.location_slug),
            col(sub.legacy_sevadar_id),
            col(sub.external_reference_id),
            col(sub.initials),
            col(sub.availability),
            col(sub.access_active),
            col(sub.unavailable_dates),
            func.row_number()
            .over(
                partition_by=(
                    col(sub.location_slug),
                    col(sub.identity_mode),
                    col(sub.legacy_sevadar_id),
                    # Long cards have no legacy integer. Use their exact text;
                    # keep short, zero-padded v1 aliases in the same partition.
                    case((col(sub.legacy_sevadar_id).is_(None), col(sub.external_reference_id))),
                    case((col(sub.identity_mode) == "guest", col(sub.id))),
                ),
                order_by=(
                    col(sub.remote_submitted_at).desc(),
                    col(sub.remote_updated_at).desc(),
                    col(sub.remote_id),
                    col(sub.id),
                ),
            )
            .label("position"),
        )
        .where(
            current_source_filter(config), destination_filter(col(sub.location_slug), destination)
        )
        .subquery()
    )
    r = ranked.c
    # A SIMS record may be imported or reactivated since the last refresh. Until sync
    # has resolved the match, never silently bypass its status or initials checks.
    same_source_person = (
        sa_select(col(Sevadar.id))
        .select_from(Sevadar)
        .join(Sangat, col(Sangat.id) == col(Sevadar.sangat_id))
        .join(Centre, col(Centre.id) == col(Sangat.centre_id))
        .where(
            or_(
                col(Sevadar.simsv1_sevadar_id) == r.legacy_sevadar_id,
                col(Sevadar.card_id) == r.external_reference_id,
            ),
            _home_scope(r.location_slug, r.centre_id, config),
        )
        .correlate(ranked)
        .exists()
    )
    query = (
        sa_select(ranked, col(Centre.name).label("source_centre_name"))
        .join(Centre, col(Centre.id) == r.centre_id)
        .where(
            r.position == 1,
            r.sevadar_id.is_(None),
            r.match_status == TourEoiMatchStatus.NOT_FOUND.value,
            r.access_active.is_(True),
            r.availability.in_(("yes", "partial")),
            or_(
                and_(r.identity_mode == "guest", func.trim(r.guest_name) != ""),
                and_(
                    r.identity_mode == "verified",
                    r.location_slug != destination,
                    func.trim(r.initials) != "",
                    ~same_source_person,
                ),
            ),
        )
    )
    if submission_id is not None:
        query = query.where(r.id == submission_id)
    if sevadar_id is not None:
        query = query.where(
            r.id.in_(
                sa_select(col(TourAllocationContact.submission_id)).where(
                    col(TourAllocationContact.confirmed_sevadar_id) == sevadar_id
                )
            )
        )
    result = []
    for row in db.execute(query).mappings():
        reference = row["external_reference_id"]
        if row["identity_mode"] == "verified" and not (
            is_card_reference(reference)
            and (int(reference) if len(reference) <= 9 else None) == row["legacy_sevadar_id"]
            and any(c.isalpha() for c in row["initials"])
        ):
            continue
        result.append(
            AllocationCandidate(
                sevadar_id=None,
                submission_id=row["id"],
                display_name=(row["guest_name"] or row["initials"]).strip(),
                source_centre_id=row["centre_id"],
                source_centre_name=labels.get(row["location_slug"], row["source_centre_name"]),
                source_location_slug=row["location_slug"],
                availability=row["availability"],
                unavailable_dates=row["unavailable_dates"],
                external_reference_id=reference,
                identity_mode=row["identity_mode"],
            )
        )
    return result


def candidates(
    db: Session,
    destination: Destination,
    *,
    sevadar_id: str | None = None,
    submission_id: str | None = None,
    config: Settings | None = None,
) -> list[AllocationCandidate]:
    """The same selection is used to populate the board and validate a write.

    Resolve duplicate submissions *before* testing availability and access:
    a newer No or revoked EOI must never resurrect an older Yes. Rank by
    original submission time, matching the EOI page, with deterministic ties.
    """
    config = config or effective_settings(db)
    sub = TourEoiSubmission
    source = aliased(Centre)
    # A verified Sydney-form applicant can belong to another SIMS home. Only
    # trust a link that still has the exact ID, not a centre-local card suffix.
    sydney_visitor = (
        and_(
            sub.location_slug == "sydney",
            sub.identity_mode == "verified",
            col(sub.centre_id) != col(Sangat.centre_id),
            or_(
                col(Sevadar.simsv1_sevadar_id) == col(sub.legacy_sevadar_id),
                col(Sevadar.card_id) == col(sub.external_reference_id),
            ),
        )
        if destination == "sydney"
        else false()
    )
    use_form_identity = or_(sub.identity_mode == "guest", sydney_visitor)
    latest = (
        sa_select(
            col(sub.id).label("submission_id"),
            col(Sevadar.id).label("sevadar_id"),
            case((use_form_identity, source.id), else_=col(Centre.id)).label("source_centre_id"),
            case((use_form_identity, source.name), else_=col(Centre.name)).label(
                "source_centre_name"
            ),
            use_form_identity.label("use_form_identity"),
            col(Sangat.first_name),
            col(Sangat.last_name),
            col(sub.external_reference_id),
            col(sub.identity_mode),
            col(sub.guest_name),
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
        .join(source, source.id == col(sub.centre_id))
        .where(
            current_source_filter(config),
            col(Centre.is_active).is_(True),
            or_(_linked_profile_scope(destination, config), sydney_visitor),
        )
    )
    if requires_active_eoi_profile(destination):
        latest = latest.where(
            col(Sevadar.status) == SevadarStatus.ACTIVE, col(Sangat.status) == SangatStatus.ACTIVE
        )
    if sevadar_id is not None:
        latest = latest.where(col(Sevadar.id) == sevadar_id)
    if destination == "sydney":
        # A newer response can be revoked or fail the initials check and thus
        # have no SIMS link to rank. Never revive the visitor's older Yes.
        other = aliased(TourEoiSubmission)
        newest_for_visitor = (
            sa_select(col(other.id))
            .where(
                other.centre_id == col(sub.centre_id),
                other.location_slug == "sydney",
                other.snapshot_present.is_(True),
                other.identity_mode == "verified",
                # Legacy numbers can repeat across centres. A confirmed match
                # to someone else is not a newer response from this visitor.
                or_(
                    other.sevadar_id.is_(None),
                    other.match_status != TourEoiMatchStatus.MATCHED.value,
                    other.sevadar_id == col(Sevadar.id),
                ),
                or_(
                    other.legacy_sevadar_id == col(Sevadar.simsv1_sevadar_id),
                    other.external_reference_id == col(Sevadar.card_id),
                ),
            )
            .order_by(
                other.remote_submitted_at.desc(),
                other.remote_updated_at.desc(),
                other.remote_id,
                other.id,
            )
            .limit(1)
            .correlate(sub, Sevadar)
            .scalar_subquery()
        )
        latest = latest.where(or_(~sydney_visitor, col(sub.id) == newest_for_visitor))
    ranked = latest.subquery()
    query = sa_select(ranked).where(
        ranked.c.position == 1,
        ranked.c.match_status == TourEoiMatchStatus.MATCHED.value,
        ranked.c.access_active.is_(True),
        ranked.c.availability.in_(("yes", "partial")),
        destination_filter(ranked.c.location_slug, destination),
    )
    if submission_id is not None:
        query = query.where(ranked.c.submission_id == submission_id)
    labels = source_labels(config)
    pool = [
        AllocationCandidate(
            sevadar_id=row["sevadar_id"],
            submission_id=row["submission_id"],
            # The workspace enriches this with SIMS names only when the profile is readable.
            display_name=(
                row["guest_name"] or row["initials"]
                if row["use_form_identity"]
                else " ".join(filter(None, (row["first_name"], row["last_name"])))
                or row["initials"]
            ),
            source_centre_id=row["source_centre_id"],
            source_centre_name=labels.get(row["location_slug"], row["source_centre_name"]),
            source_location_slug=row["location_slug"],
            availability=row["availability"],
            unavailable_dates=row["unavailable_dates"],
            external_reference_id=row["external_reference_id"],
            identity_mode=row["identity_mode"],
        )
        for row in db.execute(query).mappings()
    ]
    pool.extend(_unlinked_candidates(db, destination, submission_id, sevadar_id, config, labels))
    pool = _resolve_reviewed(db, pool, destination, config)
    if sevadar_id is not None:
        pool = [p for p in pool if p.sevadar_id == sevadar_id]
    return sorted(pool, key=lambda p: (p.display_name.casefold(), p.submission_id))


def _resolve_reviewed(
    db: Session, pool: list[AllocationCandidate], destination: Destination, config: Settings
) -> list[AllocationCandidate]:
    """Only eligible EOIs can acquire an allocation-only profile; never expand the source pool.

    Native home/ID matching and source-local latest-response ranking happen first. Fail
    closed if a later sync produces a competing native identity, an ineligible profile, or
    an additional native response for this person in the same tour (even a newer No).
    """
    sub, contact = TourEoiSubmission, TourAllocationContact
    home = aliased(Centre)
    resolved: dict[str, str | None] = {}
    ids = [p.submission_id for p in pool]
    for i in range(0, len(ids), 500):
        native = {p.submission_id: p.sevadar_id for p in pool[i : i + 500] if p.sevadar_id}
        if native:
            reserved = dict(
                db.exec(
                    select(contact.confirmed_sevadar_id, contact.submission_id)
                    .join(sub, col(sub.id) == col(contact.submission_id))
                    .where(
                        col(contact.confirmed_sevadar_id).in_(set(native.values())),
                        contact.confirmed_host == destination,
                        current_source_filter(config),
                        col(sub.access_active).is_(True),
                    )
                ).all()
            )
            for sid, pid in native.items():
                if pid in reserved and reserved[pid] != sid:
                    resolved[sid] = None
        reviewed = db.execute(
            sa_select(sub, contact, col(Sevadar.status), col(Sangat.status), col(home.is_active))
            .options(defer(col(sub.answers)), defer(col(sub.unavailable_dates)))
            .join(contact, col(contact.submission_id) == col(sub.id))
            .join(Sevadar, col(Sevadar.id) == col(contact.confirmed_sevadar_id))
            .join(Sangat, col(Sangat.id) == col(Sevadar.sangat_id))
            .join(home, home.id == col(Sangat.centre_id))
            .where(col(sub.id).in_(ids[i : i + 500]), col(contact.confirmed_host) == destination)
        ).all()
        if not reviewed:
            continue
        claimants: dict[str, set[str]] = {}
        for sid, pid in db.exec(
            select(sub.id, sub.sevadar_id).where(
                col(sub.sevadar_id).in_({c.confirmed_sevadar_id for _, c, *_ in reviewed}),
                sub.match_status == "MATCHED",
                col(sub.access_active).is_(True),
                current_source_filter(config),
                destination_filter(col(sub.location_slug), destination),
            )
        ):
            if pid:
                claimants.setdefault(pid, set()).add(sid)
        for row, overlay, role_status, person_status, active_home in reviewed:
            pid = effective_person(row, overlay)
            resolved[row.id] = (
                pid
                if pid
                and (
                    not requires_active_eoi_profile(destination)
                    or (
                        role_status == SevadarStatus.ACTIVE and person_status == SangatStatus.ACTIVE
                    )
                )
                and active_home
                and not (claimants.get(pid, set()) - {row.id})
                else None
            )
    return [
        replace(person, sevadar_id=resolved[person.submission_id])
        if person.submission_id in resolved
        else person
        for person in pool
        if person.submission_id not in resolved or resolved[person.submission_id] is not None
    ]
