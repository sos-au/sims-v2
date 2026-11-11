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


def _join_then_remove_on_waitlist_screen(authz_client, sevadar: Sevadar) -> str:
    joined = authz_client.patch(f"{API}/sevadars/{sevadar.id}", json={"on_waitlist": True})
    assert joined.status_code == 200, joined.text
    sangat = authz_client.get(f"{API}/sangat/{sevadar.sangat_id}")
    entry_id = sangat.json()["waitlist_entry_id"]
    assert entry_id, sangat.text
    removed = authz_client.patch(f"{API}/waitlist/{entry_id}", json={"status": "REMOVED"})
    assert removed.status_code == 200, removed.text
    return entry_id


def test_waitlist_screen_removal_clears_the_profile_tick(authz_client, session: Session) -> None:
    """Remove on the waitlist screen marks the entry REMOVED without deleting it.

    The sevadar and sangat profiles must still read that person as off the
    waitlist, so the status dropdown is no longer held at Pipeline.
    """
    _centre, sevadar = _seed(session, authz_client)
    _join_then_remove_on_waitlist_screen(authz_client, sevadar)

    profile = authz_client.get(f"{API}/sevadars/{sevadar.id}")
    assert profile.status_code == 200, profile.text
    assert profile.json()["on_waitlist"] is False

    sangat = authz_client.get(f"{API}/sangat/{sevadar.sangat_id}")
    assert sangat.status_code == 200, sangat.text
    assert sangat.json()["on_waitlist"] is False

    listed = authz_client.get(f"{API}/sangat", params={"on_waitlist": True})
    assert listed.status_code == 200, listed.text
    assert sevadar.sangat_id not in {row["id"] for row in listed.json()["items"]}


def test_ticking_again_restores_an_entry_removed_on_the_waitlist_screen(
    authz_client, session: Session
) -> None:
    _centre, sevadar = _seed(session, authz_client)
    entry_id = _join_then_remove_on_waitlist_screen(authz_client, sevadar)

    rejoined = authz_client.patch(f"{API}/sevadars/{sevadar.id}", json={"on_waitlist": True})

    assert rejoined.status_code == 200, rejoined.text
    assert rejoined.json()["on_waitlist"] is True
    entry = authz_client.get(f"{API}/waitlist/{entry_id}")
    assert entry.status_code == 200, entry.text
    assert entry.json()["status"] == "WAITING"
    assert entry.json()["removed_at"] is None
