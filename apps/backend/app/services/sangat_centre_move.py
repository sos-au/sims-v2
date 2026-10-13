"""Moving a sangat person between the centres this database holds.

A person's centre lives on ``sangat.centre_id``, and both the sangat and the
sevadar edit endpoints expose it. The checks a move needs are gathered here so
the two endpoints cannot drift apart: a destination the actor cannot reach, an
inactive destination, someone of the same name already there, and the database's
own refusal when live seva would be invalidated.

The human reference is deliberately left alone. It is namespaced by the centre
that owns this database rather than by the person's centre, so reissuing one in
another centre's namespace would collide with that centre's own database.

Household ownership follows the move as Spec 03 requires: a family whose only
member is moving goes with them, and a family shared with others stays put,
because the household belongs to the people left behind. The mover then gets a
one-person household of their own carrying the same address, since Decision 031
forbids leaving anyone without a family.
"""

from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from app.api.deps import assert_centre_access
from app.services import audit_service
from app.services.auth import EffectiveAccess
from app.services.family_household import create_family, link_sangat_to_family
from app.services.identifiers import allocate_human_reference_for_request
from app.services.sangat_identity import find_duplicate_sangat_id

# Raised by trg_sangat_seva_scope_update (migrations 0092, 0136).
_SEVA_SCOPE_ABORT = "centre change would invalidate"


def move_sangat_centre(
    db: Session,
    *,
    sangat_id: str,
    destination_centre_id: str | None,
    access: EffectiveAccess,
    actor_id: str,
) -> str | None:
    """Move a person to ``destination_centre_id``, returning it when applied.

    Returns ``None`` when no move is required, so a caller can fall back to the
    person's existing centre. Reads the person's current names itself, so it
    must be called *after* any name or mobile change in the same request:
    the duplicate check has to compare the values the person will end up with.
    """
    row = db.execute(
        text("SELECT centre_id, first_name, last_name, mobile FROM sangat WHERE id = :sid"),
        {"sid": sangat_id},
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sangat person not found")
    current_centre_id, first_name, last_name, mobile = row

    if destination_centre_id is None or destination_centre_id == current_centre_id:
        return None

    # A move needs access to the destination as well as the origin, or editing
    # would become a way to push a record somewhere the editor cannot follow.
    assert_centre_access(access, destination_centre_id)

    destination = db.execute(
        text("SELECT id FROM centre WHERE id = :cid AND is_active = 1"),
        {"cid": destination_centre_id},
    ).first()
    if destination is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Destination centre not found or inactive",
        )

    duplicate_id = find_duplicate_sangat_id(
        db,
        centre_id=destination_centre_id,
        first_name=first_name,
        last_name=last_name,
        mobile=mobile,
        exclude_sangat_id=sangat_id,
    )
    if duplicate_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "A sangat person with the same first name, last name and mobile "
                f"already exists in that centre (id={duplicate_id})."
            ),
        )

    try:
        db.execute(
            text(
                "UPDATE sangat SET centre_id = :cid, updated_by = :actor, "
                "updated_at = CURRENT_TIMESTAMP WHERE id = :sid"
            ),
            {"cid": destination_centre_id, "actor": actor_id, "sid": sangat_id},
        )
    except IntegrityError as exc:
        # The seva-scope trigger is the authority on eligibility, so the move is
        # attempted and its abort translated rather than the rule being
        # restated here and drifting from the schema.
        db.rollback()
        if _SEVA_SCOPE_ABORT not in str(exc.orig or exc):
            raise
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This person has active seva at events in their current centre. "
                "End or reassign that seva before moving them."
            ),
        ) from exc

    _follow_household(
        db,
        sangat_id=sangat_id,
        origin_centre_id=current_centre_id,
        destination_centre_id=destination_centre_id,
        actor_id=actor_id,
    )
    return destination_centre_id


def _follow_household(
    db: Session,
    *,
    sangat_id: str,
    origin_centre_id: str | None,
    destination_centre_id: str,
    actor_id: str,
) -> None:
    """Keep family and member in one centre after a move (Spec 03).

    ``require_family_in_centre`` refuses to create a mismatched pair, so a move
    must not leave one behind. Audit rows stay with the origin centre, matching
    the move itself.
    """
    link = db.execute(
        text("SELECT family_id FROM family_sangat WHERE sangat_id = :sid LIMIT 1"),
        {"sid": sangat_id},
    ).first()
    if link is None:
        return
    family_id = link[0]

    members = db.execute(
        text("SELECT COUNT(*) FROM family_sangat WHERE family_id = :fid"),
        {"fid": family_id},
    ).scalar_one()

    if members == 1:
        db.execute(
            text(
                "UPDATE family SET centre_id = :cid, updated_by = :actor, "
                "updated_at = CURRENT_TIMESTAMP WHERE id = :fid"
            ),
            {"cid": destination_centre_id, "actor": actor_id, "fid": family_id},
        )
        audit_service.record_registered(
            db,
            action="family.update",
            entity_type="family",
            entity_id=family_id,
            actor_id=actor_id,
            centre_id=origin_centre_id,
            field="centre_id",
            old_value=origin_centre_id,
            new_value=destination_centre_id,
        )
        return

    # Shared household: it belongs to the members staying, so the mover leaves it
    # and is minted one of their own. The address carries over because a person's
    # real address does not change when their centre does -- and carrying the
    # original state with it keeps the suburb valid for a cross-state move.
    address = db.execute(
        text("SELECT suburb, state, postcode FROM family WHERE id = :fid"),
        {"fid": family_id},
    ).first()
    if address is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Family household not found."
        )
    suburb, state, _postcode = address
    if not suburb:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This person shares a household that has no suburb recorded. "
                "Set the household address, or move them to their own household, "
                "before changing their centre."
            ),
        )

    new_family_id = create_family(
        db,
        centre_id=destination_centre_id,
        suburb=suburb,
        state=state,
        actor_id=actor_id,
    )
    allocate_human_reference_for_request(
        db,
        entity_type="family",
        entity_uuid=new_family_id,
        centre_id=destination_centre_id,
        writer_id=f"api:{actor_id}",
        created_by=actor_id,
    )
    # Replaces the membership and records its own sangat.family_assign audit row.
    link_sangat_to_family(
        db,
        sangat_id=sangat_id,
        family_id=new_family_id,
        actor_id=actor_id,
        centre_id=origin_centre_id,
    )
