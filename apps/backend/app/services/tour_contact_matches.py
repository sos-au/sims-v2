"""Compare imported contact evidence, never inferring a link from a name or phone alone."""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import defer, load_only
from sqlmodel import Session, col

from app.core import file_lock
from app.core.config import Settings
from app.core.tour_eoi_identity import identity_digest_v1, verified_reference_hash
from app.models.centre import Centre
from app.models.sangat import Sangat, SangatStatus
from app.models.seva_area import Event
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.tour_allocation import TourAllocation, TourAllocationContact, TourHost
from app.models.tour_contact_match import (
    MatchStatus,
    TourContactMatchConfirm,
    TourContactMatchPreview,
    TourContactMatchResult,
    TourContactMatchRow,
    TourContactProfile,
)
from app.models.tour_eoi import TourEoiSubmission
from app.services import audit_service, tour_allocation, tour_eoi_sync
from app.services.auth import EffectiveAccess
from app.services.comms_phone import PhoneKind, normalise_phone
from app.services.tour_allocation_candidates import (
    candidates,
    current_source_filter,
    destination_filter,
    host_centre,
    source_destination,
)
from app.services.tour_allocation_identity import (
    draft_guard,
    identity_signature,
    record_confirmation,
)
from app.services.tour_eoi_settings import effective_settings


def _name(value: str | None) -> str:
    return " ".join((value or "").casefold().split())


def full_phone(value: str | None) -> str | None:
    """Full dialable identity, including country. Never compare trailing digits.

    A domestic Indian mobile has ten digits starting 6–9; Australian domestic
    numbers start with their trunk zero. Reject truncated numbers, extensions,
    lists, placeholders, or country/length combinations we cannot validate.
    """
    text = re.sub(r"[\s().-]", "", value or "")
    if not re.fullmatch(r"\+?[0-9]+", text):
        return None
    for prefix in ("0011", "00", "+"):
        if text.startswith(prefix):
            text = "+" + text[len(prefix) :]
            break
    if re.fullmatch(r"(?:\+?91)?[6-9][0-9]{9}", text):
        number = text[-10:]  # national part after validating the entire country/number
        return "+91" + number if len(set(number)) > 1 else None
    # Sheets frequently store AU mobiles as numbers, losing just the trunk zero.
    if not re.fullmatch(r"(?:(?:0|\+?610?)[23478]|4)[0-9]{8}", text):
        return None
    normalized = normalise_phone(text)
    return (
        normalized.e164 if normalized.kind in {PhoneKind.AU_LANDLINE, PhoneKind.AU_MOBILE} else None
    )


def _masked_phone(value: str | None) -> str | None:
    digits = re.sub(r"[^0-9]", "", value or "")
    return ("••••" + digits[-4:] if len(digits) > 4 else "••••") if value else None


def _source(db: Session, destination: TourHost, value: str, config: Settings) -> str:
    slug = "-".join(value.casefold().split())
    code = dict(config.tour_eoi_location_centres).get(slug)
    if (
        not code
        or source_destination(slug) != destination
        or not db.execute(
            select(col(Centre.id)).where(col(Centre.code) == code, col(Centre.is_active).is_(True))
        ).first()
    ):
        raise HTTPException(422, "Select an active, configured source location for this host tour.")
    return slug


@dataclass(frozen=True)
class Profile:
    sevadar_id: str | None
    centre_id: str
    centre_name: str
    display_name: str
    readable: bool

    def public(self) -> TourContactProfile | None:
        if not self.readable or self.sevadar_id is None:
            return None
        return TourContactProfile(
            sevadar_id=self.sevadar_id, display_name=self.display_name, centre_name=self.centre_name
        )


type Name = tuple[str, str]
type Evidence = tuple[Name, str | None]


@dataclass
class Directory:
    exact: dict[Evidence, list[Profile]] = field(default_factory=lambda: defaultdict(list))
    names: set[Name] = field(default_factory=set)
    phones: set[str] = field(default_factory=set)
    linked: dict[str, Profile] = field(default_factory=dict)


def _directory(
    db: Session,
    access: EffectiveAccess,
    keys: set[Evidence],
    linked: set[str],
    *,
    lock: bool,
) -> Directory:
    # There is no canonical phone column, and SQL case-fold/whitespace semantics differ
    # between supported databases. Stream only identity columns and retain matches only;
    # index once for the entire import, not one national search per row.
    names = {name for name, phone in keys if phone}
    numbers: set[str] = {phone for _, phone in keys if phone}
    result = Directory()
    if not numbers and not linked:
        return result
    query = (
        select(
            col(Sevadar.id),
            col(Sevadar.status),
            col(Sangat.first_name),
            col(Sangat.last_name),
            col(Sangat.mobile),
            col(Sangat.alt_phone),
            col(Centre.id),
            col(Centre.name),
        )
        .select_from(Sangat)
        .join(Centre, col(Centre.id) == col(Sangat.centre_id))
        .outerjoin(Sevadar, col(Sevadar.sangat_id) == col(Sangat.id))
        .where(col(Sangat.status) == SangatStatus.ACTIVE, col(Centre.is_active).is_(True))
    )
    if lock:
        # Current (not a previous REPEATABLE READ snapshot) and stable through commit.
        query = query.with_for_update(read=True)
    for sid, status, first, last, mobile, alt, cid, centre in db.execute(query).yield_per(500):
        if sid and status != SevadarStatus.ACTIVE:
            continue
        name = (_name(first), _name(last))
        phones = {p for raw in (mobile, alt) if (p := full_phone(raw)) and p in numbers}
        if name not in names and not phones and sid not in linked:
            continue
        perm = "sevadar.read" if sid else "sangat.read"
        profile = Profile(
            sid,
            cid,
            centre,
            " ".join(filter(None, (first, last))).strip(),
            perm in access.permissions_for(cid),
        )
        if sid and sid in linked:
            result.linked[sid] = profile
        if profile.readable:
            result.names.add(name)
            result.phones.update(phones)
        for phone in phones:
            if (name, phone) in keys:
                result.exact[(name, phone)].append(profile)
    return result


@dataclass
class Reservations:
    people: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    hashes: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    own_drafts: dict[str, list[TourAllocation]] = field(default_factory=lambda: defaultdict(list))
    past_link: dict[str, str] = field(default_factory=dict)
    refs: Counter[str] = field(default_factory=Counter)

    def collision(self, sub: TourEoiSubmission, sid: str) -> bool:
        person_hash = identity_digest_v1(sid)
        return bool(
            (self.people[sid] | self.hashes[person_hash]) - {sub.id}
            or self.past_link.get(sub.id, person_hash) != person_hash
            or any(
                d.identity_hash != tour_allocation._digest(sub)
                or (d.person_pinned and d.sevadar_id != sid)
                or (d.observed_person_hash and d.observed_person_hash != person_hash)
                for d in self.own_drafts[sub.id]
            )
        )


def _reservations(
    db: Session, destination: TourHost, config: Settings, *, lock: bool
) -> Reservations:
    result = Reservations()
    sub = TourEoiSubmission
    existing = select(
        col(TourAllocationContact.submission_id), col(TourAllocationContact.confirmed_sevadar_id)
    ).where(col(TourAllocationContact.confirmed_host) == destination)
    for sub_id, sid in db.execute(existing.with_for_update(read=True) if lock else existing):
        if sid:
            result.people[sid].add(sub_id)
    native = select(
        col(sub.id),
        col(sub.sevadar_id),
        col(sub.location_slug),
        col(sub.identity_mode),
        col(sub.external_reference_id),
        col(sub.access_active),
    ).where(current_source_filter(config), destination_filter(col(sub.location_slug), destination))
    for sub_id, sid, slug, mode, reference, active in db.execute(
        native.with_for_update(read=True) if lock else native
    ):
        if ref := verified_reference_hash(slug, mode, reference):
            result.refs[ref] += 1
        if active and sid:
            result.people[sid].add(sub_id)
    # A historical placement still reserves its SIMS identity after a source is removed.
    host = host_centre(db, destination, config)
    if host:
        drafts = (
            select(
                TourAllocation,
                TourAllocationContact,
                col(sub.sevadar_id),
            )
            .options(
                load_only(
                    col(TourAllocationContact.last_confirmed_at),
                    col(TourAllocationContact.last_confirmed_person_hash),
                )
            )
            .join(Event, col(Event.id) == col(TourAllocation.event_id))
            .outerjoin(
                TourAllocationContact,
                col(TourAllocationContact.submission_id) == col(TourAllocation.submission_id),
            )
            .outerjoin(sub, col(sub.id) == col(TourAllocation.submission_id))
            .where(col(Event.centre_id) == host.id)
        )
        for draft, overlay, native_id in db.execute(
            drafts.with_for_update(read=True) if lock else drafts
        ):
            result.own_drafts[draft.submission_id].append(draft)
            if past_hash := draft_guard(draft, overlay):
                result.past_link[draft.submission_id] = past_hash
                result.hashes[past_hash].add(draft.submission_id)
            if native_id:
                result.people[native_id].add(draft.submission_id)
            if draft.sevadar_id:
                result.people[draft.sevadar_id].add(draft.submission_id)
            if draft.observed_person_hash:
                result.hashes[draft.observed_person_hash].add(draft.submission_id)
    return result


def _base_status(key: Evidence, directory: Directory) -> tuple[MatchStatus, str, Profile | None]:
    name, phone = key
    if not all(name) or not phone:
        return "incomplete", "Both names and a complete supported phone number are required.", None
    exact = directory.exact.get(key, [])
    visible = [p for p in exact if p.readable]
    if len(exact) > 1 and visible:
        return "ambiguous", "The full name and phone do not identify one unique profile.", None
    if visible:
        profile = visible[0]
        if not profile.sevadar_id:
            return (
                "sangat_only",
                "The contact matches Sangat, but has no active sevadar profile.",
                None,
            )
        return "ready", "First name, last name and full phone match one active sevadar.", profile
    if name in directory.names or phone in directory.phones:
        return "possible", "Only the name or phone agrees. No link can be confirmed.", None
    return "no_match", "No matching active sevadar in your available records.", None


def _review(
    db: Session, destination: TourHost, location: str, access: EffectiveAccess, *, lock: bool
) -> tuple[TourContactMatchPreview, dict[str, tuple[TourEoiSubmission, TourAllocationContact]]]:
    config = effective_settings(db)
    location = _source(db, destination, location, config)
    sub = TourEoiSubmission
    query = (
        select(sub, TourAllocationContact)
        .options(defer(col(sub.answers)), defer(col(sub.unavailable_dates)))
        .join(TourAllocationContact, col(TourAllocationContact.submission_id) == col(sub.id))
        .where(
            current_source_filter(config),
            destination_filter(col(sub.location_slug), destination),
            col(sub.access_active).is_(True),
        )
        .order_by(col(sub.location_slug), col(sub.id))
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    contacts = [
        (
            row,
            contact,
            (
                (_name(contact.first_name), _name(contact.last_name)),
                full_phone(contact.phone_number),
            ),
        )
        for row, contact in db.execute(query)
        if contact.identity_hash == identity_signature(row)
    ]
    output = TourContactMatchPreview(location=location, rows=[])
    reviewed: dict[str, tuple[TourEoiSubmission, TourAllocationContact]] = {}
    if not any(row.location_slug == location for row, _, _ in contacts):
        return output, reviewed
    reservations = _reservations(db, destination, config, lock=lock)
    # The reviewer cannot confer eligibility: ranking, verified references, guest names,
    # willingness and home-centre legacy-ID collisions follow the board's exact rules.
    eligible = {p.submission_id for p in candidates(db, destination, config=config)}
    linked = {
        sid for row, c, _ in contacts for sid in (row.sevadar_id, c.confirmed_sevadar_id) if sid
    }
    directory = _directory(db, access, {k for _, _, k in contacts}, linked, lock=lock)
    # Detect duplicate people across current uploads even before either is linked.
    # A person may have two different phone numbers, so compare profile IDs, not CSV keys.
    for row, c, key in contacts:
        if row.id in eligible:
            for p in directory.exact.get(key, []):
                if p.sevadar_id:
                    reservations.people[p.sevadar_id].add(row.id)

    for row, contact, key in contacts:
        if row.location_slug != location:
            continue
        reviewed[row.id] = (row, contact)
        status, reason, profile = _base_status(key, directory)
        token = None
        established = row.sevadar_id or contact.confirmed_sevadar_id
        ref = verified_reference_hash(
            row.location_slug, row.identity_mode, row.external_reference_id
        )
        if established:
            current = directory.linked.get(established)
            if (
                (profile and profile.sevadar_id != established)
                or (row.sevadar_id and contact.confirmed_sevadar_id not in (None, row.sevadar_id))
                or (row.sevadar_id and row.match_status != "MATCHED")
                or row.id not in eligible
                or not current
                or not current.readable
            ):
                status, reason, profile = (
                    "conflict",
                    "An existing identity cannot be confirmed from this contact.",
                    None,
                )
            else:
                status, reason, profile = (
                    "linked",
                    "This EOI already has a SIMS profile link.",
                    current,
                )
        elif row.availability not in ("yes", "partial"):
            status, reason, profile = "conflict", "This EOI is not available for allocation.", None
        elif (
            row.id not in eligible
            or row.match_status != "NOT_FOUND"
            or (ref and reservations.refs[ref] > 1)
        ):
            status, reason, profile = (
                "conflict",
                "The source identity is unresolved or has another submission.",
                None,
            )
        elif status == "ready" and profile and profile.sevadar_id:
            if reservations.collision(row, profile.sevadar_id):
                status, reason, profile = (
                    "conflict",
                    "This identity conflicts with another EOI or placement for this tour.",
                    None,
                )
            else:
                token = identity_digest_v1(
                    "contact-match-v1",
                    destination,
                    location,
                    row.id,
                    contact.identity_hash,
                    row.remote_updated_at.isoformat(),
                    str(row.guest_match_version),
                    contact.updated_at.isoformat(),
                    contact.first_name,
                    contact.last_name,
                    contact.phone_number,
                    profile.sevadar_id,
                    profile.centre_id,
                    profile.centre_name,
                    profile.display_name,
                )
        output.rows.append(
            TourContactMatchRow(
                submission_id=row.id,
                reference=row.remote_id
                if row.identity_mode == "guest"
                else row.external_reference_id,
                first_name=contact.first_name,
                last_name=contact.last_name,
                phone_number=_masked_phone(contact.phone_number),
                status=status,
                reason=reason,
                match=profile.public() if profile else None,
                review_token=token,
            )
        )
    output.rows.sort(
        key=lambda r: (_name(r.last_name), _name(r.first_name), r.reference, r.submission_id)
    )
    return output, reviewed


def preview(
    db: Session, destination: TourHost, location: str, access: EffectiveAccess
) -> TourContactMatchPreview:
    return _review(db, destination, location, access, lock=False)[0]


def confirm(
    db: Session,
    destination: TourHost,
    body: TourContactMatchConfirm,
    access: EffectiveAccess,
    actor_id: str,
) -> TourContactMatchResult:
    if len({p.submission_id for p in body.pairs}) != len(body.pairs) or len(
        {p.sevadar_id for p in body.pairs}
    ) != len(body.pairs):
        raise HTTPException(409, "A submission or profile was selected more than once.")
    handle = file_lock.try_lock(tour_eoi_sync.lock_path())
    if handle is None:
        raise HTTPException(409, "Tour EOIs are being updated. Refresh and try again.")
    try:
        if db.get_bind().dialect.name == "sqlite":
            db.execute(
                update(TourAllocationContact)
                .where(col(TourAllocationContact.id) == "")
                .values(updated_at=col(TourAllocationContact.updated_at))
            )
        review, submissions = _review(db, destination, body.location, access, lock=True)
        rows = {r.submission_id: r for r in review.rows}
        for pair in body.pairs:
            evidence = rows.get(pair.submission_id)
            if (
                not evidence
                or evidence.status != "ready"
                or not evidence.match
                or evidence.match.sevadar_id != pair.sevadar_id
                or evidence.review_token != pair.review_token
            ):
                raise HTTPException(
                    409,
                    "A reviewed match changed or is no longer available. Refresh and review again.",
                )
        for pair in sorted(body.pairs, key=lambda p: p.submission_id):
            row, contact = submissions[pair.submission_id]
            record_confirmation(contact, destination, pair.sevadar_id, actor_id)
            db.add(contact)
            audit_service.record_registered(
                db,
                action="tour_allocation.contact_confirm",
                entity_type="tour_eoi_submission",
                entity_id=row.id,
                actor_id=actor_id,
                centre_id=row.centre_id,
                field="confirmed_sevadar_id",
                new_value=pair.sevadar_id,
            )
        db.commit()
        return TourContactMatchResult(confirmed=len(body.pairs))
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            409, "A conflicting link now exists. Refresh and review again."
        ) from exc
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
