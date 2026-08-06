"""Physical ID-card register — issue, transition, replace (Plan 08 Package 2a)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.id_card import IdCard, IdCardStatus
from app.models.role_enum import Role
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar, SevdarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole

API = "/api/v1/id-cards"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _make_centre(session: Session, code: str = "MEL") -> Centre:
    centre = Centre(name=f"Centre {code}", code=code, state="VIC")
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _make_user(session: Session, username: str = "idcard-admin") -> User:
    user = User(username=username, email=f"{username}@sims.org.au")
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _assign(session: Session, user: User, centre_id: str, role: Role = Role.CENTRE_ADMIN) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def _make_sevadar(session: Session, centre_id: str, first_name: str = "Card") -> Sevadar:
    sangat = Sangat(centre_id=centre_id, first_name=first_name, last_name="Holder")
    session.add(sangat)
    session.flush()
    sd = Sevadar(
        sangat_id=sangat.id,
        status=SevdarStatus.ACTIVE,
        legacy_sevadar_id=4242,
    )
    session.add(sd)
    session.commit()
    session.refresh(sd)
    return sd


def test_issue_list_and_one_live_card(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sd = _make_sevadar(session, centre.id)

    created = authz_client.post(
        API,
        json={
            "sevadar_id": sd.id,
            "expires_at": (date.today() + timedelta(days=365)).isoformat(),
            "initial_status": "READY",
            "comments": "first issue",
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["status"] == "READY"
    assert body["card_code"] == "IDC-4242"
    assert body["sevadar_first_name"] == "Card"
    assert body["is_expired"] is False
    assert any(e["event_type"] == "ISSUED" for e in body["events"])
    assert any(e["event_type"] == "MARKED_READY" for e in body["events"])
    listed = authz_client.get(API, params={"centre_id": centre.id, "sevadar_id": sd.id})
    assert listed.status_code == 200, listed.text
    assert listed.json()["total"] == 1

    conflict = authz_client.post(API, json={"sevadar_id": sd.id, "initial_status": "DRAFT"})
    assert conflict.status_code == 409, conflict.text


def test_distribution_handover_and_replace(authz_client, session: Session) -> None:
    centre = _make_centre(session, "SYD")
    user = _make_user(session, "idcard-ops")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sd = _make_sevadar(session, centre.id, "Handover")

    issued = authz_client.post(API, json={"sevadar_id": sd.id, "initial_status": "DRAFT"})
    assert issued.status_code == 201, issued.text
    card_id = issued.json()["id"]

    for to_status, payload in [
        ("READY", {}),
        ("PRINTED", {}),
        ("DISTRIBUTION_PENDING", {}),
        (
            "ACTIVE",
            {
                "handover": {"handed_to": "SELF"},
            },
        ),
    ]:
        res = authz_client.post(
            f"{API}/{card_id}/transition",
            json={"to_status": to_status, **payload},
        )
        assert res.status_code == 200, f"{to_status}: {res.text}"
        assert res.json()["status"] == to_status

    active = authz_client.get(f"{API}/{card_id}")
    assert active.json()["handed_to"] == "SELF"
    assert active.json()["handed_over_at"] is not None

    replaced = authz_client.post(f"{API}/{card_id}/replace", json={})
    assert replaced.status_code == 201, replaced.text
    new_card = replaced.json()
    assert new_card["status"] == "DRAFT"
    assert new_card["replaces_id"] == card_id
    assert new_card["id"] != card_id

    old = authz_client.get(f"{API}/{card_id}")
    assert old.json()["status"] == "REPLACED"
    assert old.json()["replaced_by_id"] == new_card["id"]

    live = session.exec(select(IdCard).where(IdCard.active_key == sd.id)).all()
    assert len(live) == 1
    assert live[0].id == new_card["id"]


def test_revoke_requires_permission(authz_client, session: Session) -> None:
    centre = _make_centre(session, "BNE")
    admin = _make_user(session, "idcard-ca")
    coord = _make_user(session, "idcard-coord")
    _assign(session, admin, centre.id, Role.CENTRE_ADMIN)
    _assign(session, coord, centre.id, Role.COORDINATOR)
    sd = _make_sevadar(session, centre.id, "Revoke")

    authz_client.set_user(admin)
    issued = authz_client.post(API, json={"sevadar_id": sd.id, "initial_status": "READY"})
    card_id = issued.json()["id"]
    for to_status in ("PRINTED", "DISTRIBUTION_PENDING"):
        authz_client.post(f"{API}/{card_id}/transition", json={"to_status": to_status})
    authz_client.post(
        f"{API}/{card_id}/transition",
        json={"to_status": "ACTIVE", "handover": {"handed_to": "SELF"}},
    )

    authz_client.set_user(coord)
    denied = authz_client.post(
        f"{API}/{card_id}/transition",
        json={"to_status": "REVOKED", "reason": "lost"},
    )
    assert denied.status_code == 403, denied.text

    authz_client.set_user(admin)
    revoked = authz_client.post(
        f"{API}/{card_id}/transition",
        json={"to_status": "REVOKED", "reason": "lost"},
    )
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["status"] == "REVOKED"
    assert revoked.json()["status"] == IdCardStatus.REVOKED.value


def test_exceptional_transition_requires_reason(authz_client, session: Session) -> None:
    centre = _make_centre(session, "ADL")
    user = _make_user(session, "idcard-reason")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sd = _make_sevadar(session, centre.id, "Reason")

    issued = authz_client.post(API, json={"sevadar_id": sd.id, "initial_status": "DRAFT"})
    assert issued.status_code == 201, issued.text
    denied = authz_client.post(
        f"{API}/{issued.json()['id']}/transition",
        json={"to_status": "VOID"},
    )
    assert denied.status_code == 422, denied.text
