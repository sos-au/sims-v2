"""Plan 07 cross-centre related-ID mismatch coverage."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
from fastapi import HTTPException
from sqlmodel import Session, select

from app.api.routes.rotation import (
    WaitlistIntakeRequest,
    intake_waitlist,
    submit_feedback,
)
from app.api.routes.seva_areas import list_event_types, list_seva_areas, update_seva_area
from app.api.routes.waitlist import WaitlistEntryUpdate, add_to_waitlist, update_waitlist_entry
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.rotation import LeadFeedbackCreate, RotationCycle, RotationProposal
from app.models.sangat import GenderEnum, Sangat
from app.models.seva_area import EventType, SevaArea, SevaAreaUpdate
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.models.waitlist import (
    WaitlistEntry,
    WaitlistEntryCreate,
    WaitlistType,
)
from app.services.auth import get_effective_access

pytestmark = pytest.mark.unit


def _world(session: Session) -> dict[str, object]:
    centre_a = Centre(name="Auth Centre A", code="AUTH-A")
    centre_b = Centre(name="Auth Centre B", code="AUTH-B")
    session.add_all([centre_a, centre_b])
    session.flush()
    sangat_a = Sangat(
        centre_id=centre_a.id,
        first_name="Asha",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    sangat_b = Sangat(
        centre_id=centre_b.id,
        first_name="Bina",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    waitlist_type = WaitlistType(code="AUTH-SATSANG", name="Auth Satsang")
    event_type = EventType(code="AUTH-ROT", name="Auth Rotation")
    session.add_all([sangat_a, sangat_b, waitlist_type, event_type])
    session.flush()
    category = SevaArea(
        parent_centre_id=centre_a.id,
        event_type_id=event_type.id,
        name="Auth Category",
        code="AUTH.CATEGORY",
        depth=0,
    )
    session.add(category)
    session.flush()
    entry_a = WaitlistEntry(
        sangat_id=sangat_a.id,
        waitlist_type_id=waitlist_type.id,
        centre_id=centre_a.id,
        original_waitlisted_at=date.today(),
    )
    entry_b = WaitlistEntry(
        sangat_id=sangat_b.id,
        waitlist_type_id=waitlist_type.id,
        centre_id=centre_b.id,
        original_waitlisted_at=date.today(),
    )
    cycle = RotationCycle(
        centre_id=centre_a.id,
        category_area_id=category.id,
        name="Auth cycle",
        cycle_year=2026,
    )
    proposal = RotationProposal(rotation_cycle_id=cycle.id, sangat_id=sangat_a.id)
    session.add_all([entry_a, entry_b, cycle, proposal])
    session.commit()
    return {
        "centre_a": centre_a,
        "centre_b": centre_b,
        "sangat_a": sangat_a,
        "sangat_b": sangat_b,
        "entry_a": entry_a,
        "entry_b": entry_b,
        "cycle": cycle,
        "proposal": proposal,
        "waitlist_type": waitlist_type,
        "category": category,
    }


def _user(session: Session, username: str, centre_id: str) -> User:
    user = User(username=username, email=f"{username}@example.invalid")
    session.add(user)
    session.flush()
    role = session.exec(select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre_id))
    session.commit()
    return user


def test_waitlist_rejects_mismatched_sangat_and_caller(session: Session) -> None:
    world = _world(session)
    centre_a = world["centre_a"]
    centre_b = world["centre_b"]
    actor = _user(session, "waitlist-actor", centre_a.id)
    caller = _user(session, "waitlist-caller", centre_b.id)
    access = get_effective_access(session, actor.id)

    with pytest.raises(HTTPException) as mismatch:
        add_to_waitlist(
            db=session,
            current_user=actor,
            access=access,
            body=WaitlistEntryCreate(
                sangat_id=world["sangat_b"].id,
                waitlist_type_id=world["waitlist_type"].id,
                centre_id=centre_a.id,
                original_waitlisted_at=date.today(),
            ),
        )
    assert mismatch.value.status_code == 409

    with pytest.raises(HTTPException) as caller_mismatch:
        update_waitlist_entry(
            db=session,
            current_user=actor,
            access=access,
            entry_id=world["entry_a"].id,
            body=WaitlistEntryUpdate(assigned_caller_id=caller.id),
        )
    assert caller_mismatch.value.status_code == 409


def test_rotation_rejects_foreign_waitlist_entry_and_feedback_person(session: Session) -> None:
    world = _world(session)
    actor = _user(session, "rotation-actor", world["centre_a"].id)
    access = get_effective_access(session, actor.id)

    with pytest.raises(HTTPException) as intake_mismatch:
        intake_waitlist(
            db=session,
            current_user=actor,
            access=access,
            cycle_id=world["cycle"].id,
            body=WaitlistIntakeRequest(waitlist_entry_ids=[world["entry_b"].id]),
        )
    assert intake_mismatch.value.status_code == 409

    with pytest.raises(HTTPException) as feedback_mismatch:
        submit_feedback(
            db=session,
            current_user=actor,
            access=access,
            proposal_id=world["proposal"].id,
            body=LeadFeedbackCreate(
                sangat_id=world["sangat_b"].id,
                seva_area_id=world["category"].id,
                submitted_at=datetime.now(UTC),
            ),
        )
    assert feedback_mismatch.value.status_code == 409


def test_seva_area_collection_selector_scope_and_reorder(session: Session) -> None:
    centre = Centre(name="Catalogue Centre", code="CATALOGUE")
    event_type = EventType(code="CATALOGUE-ET", name="Catalogue event type")
    session.add_all([centre, event_type])
    session.commit()
    session.refresh(centre)
    session.refresh(event_type)
    first = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event_type.id,
        name="First",
        code="CATALOGUE.FIRST",
        depth=0,
        sort_order=0,
    )
    second = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event_type.id,
        name="Second",
        code="CATALOGUE.SECOND",
        depth=0,
        sort_order=0,
    )
    session.add_all([first, second])
    session.commit()
    session.refresh(first)
    session.refresh(second)
    user = _user(session, "catalogue-admin", centre.id)
    access = get_effective_access(session, user.id)

    areas = list_seva_areas(
        db=session,
        current_user=user,
        access=access,
        centre_id=centre.id,
        category=None,
        event_type=None,
        depth=None,
        flat=False,
        include_inactive=False,
    )
    assert [area.id for area in areas] == [first.id, second.id]
    assert [option.id for option in list_event_types(db=session, current_user=user)] == [
        event_type.id
    ]

    updated = update_seva_area(
        db=session,
        current_user=user,
        access=access,
        area_id=second.id,
        body=SevaAreaUpdate(reorder="up"),
    )
    session.refresh(first)
    session.refresh(second)
    assert updated.id == second.id
    assert second.sort_order < first.sort_order
