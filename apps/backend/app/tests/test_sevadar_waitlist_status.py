"""Seva waitlist status outcomes on the sevadar edit screen."""

from __future__ import annotations

import pytest
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.models.waitlist import WaitlistType

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]
API = "/api/v1"


def _seed(session: Session, authz_client) -> tuple[Centre, Sevadar]:
    centre = Centre(name="Melbourne", code="MEL", state="VIC")
    session.add(centre)
    session.add(WaitlistType(code="SATSANG", name="Satsang"))
    session.flush()
    user = User(username="waitlist-admin", email="waitlist-admin@sims.org.au")
    session.add(user)
    session.flush()
    role = session.exec(select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre.id))
    sangat = Sangat(
        centre_id=centre.id,
        first_name="Anaiysha",
        last_name="Singh",
        title="MS",
        gender=GenderEnum.FEMALE,
        mobile="0400111222",
    )
    session.add(sangat)
    session.flush()
    sevadar = Sevadar(
        sangat_id=sangat.id,
        status=SevadarStatus.ACTIVE,
        birth_year=1990,
        current_occupation="Student",
        email="anaiysha@example.invalid",
    )
    session.add(sevadar)
    session.commit()
    session.refresh(sevadar)
    authz_client.set_user(user)
    return centre, sevadar


def test_waitlist_tick_converts_to_pipeline_despite_submitted_active_status(
    authz_client, session: Session
) -> None:
    """The edit form always submits its status dropdown.

    A sevadar with no active seva must still land on Pipeline: the submitted
    status must not overwrite the waitlist conversion.
    """
    _centre, sevadar = _seed(session, authz_client)

    response = authz_client.patch(
        f"{API}/sevadars/{sevadar.id}",
        json={"on_waitlist": True, "status": "Active"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["on_waitlist"] is True
    assert response.json()["status"] == "Pipeline"
    session.refresh(sevadar)
    assert sevadar.status is SevadarStatus.PIPELINE


def test_waitlist_tick_is_not_undone_by_automatic_promotion(authz_client, session: Session) -> None:
    """A complete application must not promote straight back out of the tick."""
    _centre, sevadar = _seed(session, authz_client)

    response = authz_client.patch(f"{API}/sevadars/{sevadar.id}", json={"on_waitlist": True})

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "Pipeline"
    session.refresh(sevadar)
    assert sevadar.status is SevadarStatus.PIPELINE
