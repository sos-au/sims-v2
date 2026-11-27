"""Allocation-only identity evidence; none of these helpers change the upstream mirror."""

from app.core.time import utc_now
from app.core.tour_eoi_identity import identity_digest_v1
from app.models.tour_allocation import TourAllocation, TourAllocationContact, TourHost
from app.models.tour_eoi import TourEoiSubmission


def identity_signature(row: TourEoiSubmission) -> str:
    return identity_digest_v1(
        row.remote_id,
        row.form_id,
        row.location_slug,
        row.centre_id,
        row.identity_mode,
        row.external_reference_id,
        row.initials,
        row.guest_name,
    )


def effective_person(
    row: TourEoiSubmission | None, contact: TourAllocationContact | None
) -> str | None:
    """Identity only, not permission or eligibility. A conflicting sync never overrides a review."""
    if row is None:
        return None
    native = row.sevadar_id if row.match_status == "MATCHED" else None
    if contact and contact.confirmed_sevadar_id:
        if (
            row.snapshot_present
            and row.access_active
            and contact.identity_hash == identity_signature(row)
            and (
                (row.match_status == "NOT_FOUND" and row.sevadar_id is None)
                or native == contact.confirmed_sevadar_id
            )
        ):
            return contact.confirmed_sevadar_id
        return None
    return native


def record_confirmation(
    contact: TourAllocationContact, destination: TourHost, profile_id: str, actor_id: str
) -> None:
    """Called only with a freshly validated and locked review. No profile, EOI or draft writes."""
    contact.confirmed_host = destination
    contact.confirmed_sevadar_id = profile_id
    contact.last_confirmed_person_hash = identity_digest_v1(profile_id)
    contact.updated_at, contact.updated_by = utc_now(), actor_id
    contact.last_confirmed_at = contact.updated_at


def draft_guard(plan: TourAllocation, contact: TourAllocationContact | None) -> str | None:
    """An EOI-only placement made *after* a withdrawn confirmation never belonged to that person."""
    if contact and contact.last_confirmed_at and plan.created_at <= contact.last_confirmed_at:
        return contact.last_confirmed_person_hash
    return None
