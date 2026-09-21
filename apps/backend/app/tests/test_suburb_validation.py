"""Canonical suburb validation and postcode derivation tests."""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from sqlmodel import Session, select

from app.models.centre import AustralianState, Centre
from app.models.family import Family
from app.models.role_enum import Role
from app.models.suburb import Suburb
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.family_household import create_family
from app.services.suburb_validation import suburb_postcode, validate_suburb

pytestmark = pytest.mark.unit


def test_validation_is_case_insensitive_and_returns_catalogue_postcode(session: Session) -> None:
    suburb = Suburb(name="Carlton", state=AustralianState.VIC, postcode="3053")
    session.add(suburb)
    session.commit()

    canonical = validate_suburb(session, suburb=" carlton ", state="VIC")

    assert canonical.id == suburb.id
    assert canonical.name == "Carlton"
    assert suburb_postcode(session, suburb="CARLTON", state=AustralianState.VIC) == "3053"


def test_validation_rejects_missing_state_and_non_catalogue_suburbs(session: Session) -> None:
    session.add(Suburb(name="Carlton", state=AustralianState.VIC, postcode="3053"))
    session.commit()

    with pytest.raises(HTTPException, match="state is required"):
        validate_suburb(session, suburb="Carlton", state=None)
    with pytest.raises(HTTPException, match="canonical list"):
        validate_suburb(session, suburb="Richmond", state="VIC")


def test_family_creation_uses_canonical_name_and_postcode(session: Session) -> None:
    centre = Centre(name="Melbourne", code="VAL", state=AustralianState.VIC)
    suburb = Suburb(name="Carlton", state=AustralianState.VIC, postcode="3053")
    session.add_all([centre, suburb])
    actor = User(username="validation-test", email="validation-test@sims.org.au")
    session.add(actor)
    session.commit()
    session.refresh(actor)
    role_row = session.exec(
        select(RoleModel).where(RoleModel.name == Role.NATIONAL_ADMIN.value)
    ).one()
    session.add(UserCentreRole(user_id=actor.id, role_id=role_row.id, centre_id=None))
    session.commit()
    session.refresh(centre)

    family_id = create_family(
        session,
        centre_id=centre.id,
        suburb="carlton",
        state="VIC",
        postcode="9999",
        actor_id=actor.id,
    )
    family = session.exec(select(Family).where(Family.id == family_id)).one()

    assert family.suburb == "Carlton"
    assert family.state == AustralianState.VIC
    assert family.postcode == "3053"
