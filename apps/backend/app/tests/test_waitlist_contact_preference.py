"""PATCH /waitlist/{id} — sangat-level contact_preference updates.

The preference lives on the linked sangat person (not the waitlist entry) and
is written through the waitlist PATCH so callers with only ``waitlist.write``
(e.g. COORDINATOR, who has no ``sangat.write``) can record "happy to be
contacted?" answers from the calling workflow — one at a time from the detail
page, or via the list page's bulk bar.
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import ContactPreference, GenderEnum, Sangat
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.models.waitlist import WaitlistEntry, WaitlistType

API = "/api/v1/waitlist"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _make_centre(session: Session, code: str = "WCP") -> Centre:
    centre = Centre(name=f"Centre {code}", code=code, state="VIC")
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _make_coordinator(session: Session, centre_id: str) -> User:
    user = User(username="wcp-coordinator", email="wcp-coordinator@sims.org.au")
    session.add(user)
    session.commit()
    session.refresh(user)
    role_row = session.exec(select(RoleModel).where(RoleModel.name == Role.COORDINATOR.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()
    return user


def _waitlisted_sangat(session: Session) -> tuple[Centre, Sangat, WaitlistEntry]:
    centre = _make_centre(session)
    sangat = Sangat(
        centre_id=centre.id,
        first_name="Asha",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    wl_type = WaitlistType(code="SATSANG", name="Satsang")
    session.add(sangat)
    session.add(wl_type)
    session.commit()
    session.refresh(sangat)
    session.refresh(wl_type)

    entry = WaitlistEntry(
        sangat_id=sangat.id,
        waitlist_type_id=wl_type.id,
        centre_id=centre.id,
        position=1,
        original_waitlisted_at=date(2024, 1, 10),
    )
    session.add(entry)
    session.commit()
    session.refresh(entry)
    return centre, sangat, entry


def _preference_audits(session: Session, sangat_id: str) -> list[AuditLog]:
    return list(
        session.exec(
            select(AuditLog).where(
                AuditLog.entity_type == "sangat",
                AuditLog.entity_id == sangat_id,
                AuditLog.field == "contact_preference",
            )
        ).all()
    )


def test_patch_sets_sangat_contact_preference_and_audits(authz_client, session):
    centre, sangat, entry = _waitlisted_sangat(session)
    authz_client.set_user(_make_coordinator(session, centre.id))

    resp = authz_client.patch(f"{API}/{entry.id}", json={"contact_preference": "YES"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["contact_preference"] == "YES"

    session.expire_all()
    stored = session.get(Sangat, sangat.id)
    assert stored is not None
    assert stored.contact_preference == ContactPreference.YES

    audits = _preference_audits(session, sangat.id)
    assert len(audits) == 1
    assert audits[0].old_value == "UNSPECIFIED"
    assert audits[0].new_value == "YES"
    assert audits[0].action == "sangat.update"
    assert audits[0].centre_id == centre.id


def test_patch_same_preference_is_a_noop(authz_client, session):
    centre, sangat, entry = _waitlisted_sangat(session)
    authz_client.set_user(_make_coordinator(session, centre.id))

    first = authz_client.patch(f"{API}/{entry.id}", json={"contact_preference": "NO"})
    assert first.status_code == 200, first.text
    repeat = authz_client.patch(f"{API}/{entry.id}", json={"contact_preference": "NO"})
    assert repeat.status_code == 200, repeat.text

    # The repeat write changed nothing → still exactly one audit row.
    assert len(_preference_audits(session, sangat.id)) == 1


def test_patch_rejects_unknown_preference(authz_client, session):
    centre, sangat, entry = _waitlisted_sangat(session)
    authz_client.set_user(_make_coordinator(session, centre.id))

    resp = authz_client.patch(f"{API}/{entry.id}", json={"contact_preference": "MAYBE"})
    assert resp.status_code == 422

    session.expire_all()
    stored = session.get(Sangat, sangat.id)
    assert stored is not None
    assert stored.contact_preference == ContactPreference.UNSPECIFIED
    assert _preference_audits(session, sangat.id) == []


def test_patch_rejects_null_preference(authz_client, session):
    centre, sangat, entry = _waitlisted_sangat(session)
    authz_client.set_user(_make_coordinator(session, centre.id))

    response = authz_client.patch(f"{API}/{entry.id}", json={"contact_preference": None})
    assert response.status_code == 422

    session.expire_all()
    stored = session.get(Sangat, sangat.id)
    assert stored is not None
    assert stored.contact_preference == ContactPreference.UNSPECIFIED
    assert _preference_audits(session, sangat.id) == []


def test_patch_rejects_cross_centre_sangat_link(authz_client, session):
    centre, sangat, entry = _waitlisted_sangat(session)
    other_centre = _make_centre(session, "OTHER")
    sangat.centre_id = other_centre.id
    session.add(sangat)
    session.commit()
    authz_client.set_user(_make_coordinator(session, centre.id))

    response = authz_client.patch(f"{API}/{entry.id}", json={"contact_preference": "YES"})
    assert response.status_code == 409

    session.expire_all()
    stored = session.get(Sangat, sangat.id)
    assert stored is not None
    assert stored.contact_preference == ContactPreference.UNSPECIFIED
    assert _preference_audits(session, sangat.id) == []


def test_detail_and_list_project_contact_preference(authz_client, session):
    centre, sangat, entry = _waitlisted_sangat(session)
    sangat.contact_preference = ContactPreference.NO
    session.add(sangat)
    session.commit()
    authz_client.set_user(_make_coordinator(session, centre.id))

    detail = authz_client.get(f"{API}/{entry.id}")
    assert detail.status_code == 200, detail.text
    assert detail.json()["contact_preference"] == "NO"

    listing = authz_client.get(API, params={"centre_id": centre.id})
    assert listing.status_code == 200, listing.text
    items = listing.json()["items"]
    assert [item["contact_preference"] for item in items] == ["NO"]
