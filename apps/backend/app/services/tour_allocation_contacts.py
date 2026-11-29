"""Import local planner contacts onto a current, source-qualified response, never a SIMS profile."""

from collections import Counter, defaultdict

from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy import select as sa_select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import defer
from sqlmodel import Session, col, select

from app.core.config import Settings
from app.core.time import utc_now
from app.models.centre import Centre
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar
from app.models.tour_allocation import (
    TourAllocationCandidate,
    TourAllocationContact,
    TourContactImport,
    TourContactImportResult,
    TourContactIssue,
    TourContactRow,
    TourHost,
)
from app.models.tour_eoi import TourEoiSubmission
from app.services import audit_service
from app.services.auth import EffectiveAccess
from app.services.tour_allocation_candidates import current_source_filter, source_destination
from app.services.tour_allocation_identity import identity_signature
from app.services.tour_eoi_settings import effective_settings


def _source(value: str) -> str:
    return "-".join(value.strip().casefold().split())


def _invalid(row: TourContactRow, location: str) -> str | None:
    if _source(row.location) != location:
        return "Row location does not match the selected source location."
    if not row.id or len(row.id) > 64:
        return "A valid ID is required."
    if not (row.first_name or row.last_name or row.phone_number):
        return "No name or phone number supplied."
    if any(len(n) > 150 or (n and not n.isprintable()) for n in (row.first_name, row.last_name)):
        return "Name is too long or contains control characters."
    phone = row.phone_number
    if phone and (
        len(phone) > 48
        or not any(c.isdecimal() for c in phone)
        or not all(c.isdecimal() or c in "+-.() /" for c in phone)
    ):
        return "Phone number must contain digits and optional telephone punctuation."
    return None


def import_contacts(
    db: Session, destination: TourHost, body: TourContactImport, actor_id: str
) -> TourContactImportResult:
    config = effective_settings(db)
    location = _source(body.location)
    code = dict(config.tour_eoi_location_centres).get(location)
    if not code or source_destination(location) != destination:
        raise HTTPException(422, "Select a configured source location for this host tour.")
    centre = db.exec(
        select(Centre).where(Centre.code == code, col(Centre.is_active).is_(True))
    ).one_or_none()
    if centre is None:
        raise HTTPException(422, "The source location's SIMS centre is not active.")

    # Select only submitted IDs in this source, not all its contact details or form answers.
    # Chunk the three IN clauses below the legacy SQLite parameter limit. Do the final
    # exact match (including leading zeros) independently of database collation.
    valid_source = [row for row in body.rows if _source(row.location) == location]
    keys = sorted({row.id for row in valid_source if row.id and len(row.id) <= 64})
    indexed: dict[str, set[str]] = defaultdict(set)
    by_id = {}
    submodel = TourEoiSubmission
    for offset in range(0, len(keys), 250):
        part = keys[offset : offset + 250]
        for submission, contact in db.exec(
            select(submodel, TourAllocationContact)
            .options(defer(col(submodel.answers)), defer(col(submodel.unavailable_dates)))
            .outerjoin(
                TourAllocationContact, col(TourAllocationContact.submission_id) == submodel.id
            )
            .where(
                current_source_filter(config),
                submodel.centre_id == centre.id,
                submodel.location_slug == location,
                or_(
                    col(submodel.external_reference_id).in_(part),
                    col(submodel.id).in_(part),
                    col(submodel.remote_id).in_(part),
                ),
            )
            .with_for_update()
        ).all():
            by_id[submission.id] = (submission, contact)
            if submission.identity_mode == "guest":
                for key in (submission.id, submission.remote_id):
                    indexed[key].add(submission.id)
            elif submission.identity_mode == "verified" and submission.external_reference_id:
                indexed[submission.external_reference_id].add(submission.id)

    # Count duplicates *before* writing. Multiple guest aliases referring to one
    # response are just as ambiguous as two rows carrying exactly the same ID.
    id_counts = Counter(row.id for row in valid_source)
    target_counts = Counter(
        next(iter(indexed[row.id])) for row in valid_source if len(indexed[row.id]) == 1
    )
    result = TourContactImportResult()
    for rownum, row in enumerate(body.rows, 2):
        issue = _invalid(row, location)
        matches = indexed.get(row.id, set())
        if not issue:
            if id_counts[row.id] > 1:
                issue = "Duplicate ID in the upload."
            elif not matches:
                issue = "No current submission with this ID in the selected location."
            elif len(matches) > 1:
                issue = "Ambiguous ID: more than one current submission matches."
            elif target_counts[next(iter(matches))] > 1:
                issue = "Duplicate rows identify the same submission."
        if issue:
            result.issues.append(TourContactIssue(row=rownum, reason=issue))
            continue
        sub, existing = by_id[next(iter(matches))]
        if not sub.access_active:
            result.issues.append(
                TourContactIssue(row=rownum, reason="Access to this submission was revoked.")
            )
            continue
        signature = identity_signature(sub)
        replacing = existing is None or existing.identity_hash != signature
        contact = existing or TourAllocationContact(
            submission_id=sub.id, identity_hash=signature, created_by=actor_id
        )
        changes = dict(
            first_name=row.first_name or None,
            last_name=row.last_name or None,
            phone_number=row.phone_number or None,
        )
        changed = replacing
        for field, value in changes.items():
            if (value is not None or replacing) and getattr(contact, field) != value:
                setattr(contact, field, value)
                changed = True
        if changed:
            # A correction is new evidence, not permission to move a confirmed profile.
            # The previous hash still protects placements made before confirmation.
            contact.confirmed_host = None
            contact.confirmed_sevadar_id = None
            contact.identity_hash = signature
            contact.updated_at = utc_now()
            contact.updated_by = actor_id
            db.add(contact)
            if existing is None:
                result.created += 1
            else:
                result.updated += 1
        else:
            result.unchanged += 1
    result.skipped = len(result.issues)
    try:
        audit_service.record_registered(
            db,
            action="tour_allocation.contacts_import",
            entity_type="tour_eoi_source",
            entity_id=centre.id,
            centre_id=centre.id,
            actor_id=actor_id,
            field="result",
            new_value=(
                f"{location}: created={result.created} updated={result.updated} "
                f"unchanged={result.unchanged} skipped={result.skipped}"
            ),
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Contacts changed concurrently. Retry the upload.") from exc
    return result


def enrich_contacts(
    db: Session,
    candidates: list[TourAllocationCandidate],
    access: EffectiveAccess | None,
    config: Settings,
) -> None:
    """Read in batches only for people already present in the planner's workspace."""
    for i in range(0, len(candidates), 500):
        batch = candidates[i : i + 500]
        ids = [p.submission_id for p in batch]
        overlays = {
            sub.id: contact
            for sub, contact in db.exec(
                select(TourEoiSubmission, TourAllocationContact)
                .options(
                    defer(col(TourEoiSubmission.answers)),
                    defer(col(TourEoiSubmission.unavailable_dates)),
                )
                .join(
                    TourAllocationContact,
                    col(TourAllocationContact.submission_id) == col(TourEoiSubmission.id),
                )
                .where(
                    col(TourEoiSubmission.id).in_(ids),
                    current_source_filter(config),
                    col(TourEoiSubmission.access_active).is_(True),
                )
            ).all()
            if contact.identity_hash == identity_signature(sub)
        }
        linked = [p.sevadar_id for p in batch if p.sevadar_id is not None]
        profiles = {}
        if access and linked:
            profiles = {
                sid: (first, last, mobile or alt)
                for sid, cid, first, last, mobile, alt in db.execute(
                    sa_select(
                        col(Sevadar.id),
                        col(Sangat.centre_id),
                        col(Sangat.first_name),
                        col(Sangat.last_name),
                        col(Sangat.mobile),
                        col(Sangat.alt_phone),
                    )
                    .join(Sangat, col(Sangat.id) == col(Sevadar.sangat_id))
                    .where(col(Sevadar.id).in_(linked))
                ).all()
                if "sevadar.read" in access.permissions_for(cid)
            }
        for candidate in batch:
            contact = overlays.get(candidate.submission_id)
            profile = profiles.get(candidate.sevadar_id) if candidate.sevadar_id else None
            first, last, phone = profile or (None, None, None)
            candidate.first_name = (contact.first_name if contact else None) or first
            candidate.last_name = (contact.last_name if contact else None) or last
            candidate.phone_number = (contact.phone_number if contact else None) or phone
            candidate.display_name = (
                " ".join(filter(None, (candidate.first_name, candidate.last_name)))
                or candidate.display_name
            )
