"""Physical ID-card register — issue, transition, replace (Plan 08 Package 2a)."""

from __future__ import annotations

import pytest
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.database_centre import DatabaseCentre
from app.models.id_card import IdCard, IdCardStatus
from app.models.qr_credential import QrCredential, QrCredentialKind
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole

API = "/api/v1/id-cards"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _make_centre(session: Session, code: str = "MEL") -> Centre:
    centre = Centre(name=f"Centre {code}", code=code, state="VIC")
    session.add(centre)
    session.flush()
    session.add(DatabaseCentre(centre_id=centre.id))
    session.commit()
    session.refresh(centre)
    return centre


def _make_user(session: Session, username: str = "idcard-admin") -> User:
    user = User(username=username, email=f"{username}@sims.org.au")
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _assign(
    session: Session, user: User, centre_id: str | None, role: Role = Role.CENTRE_ADMIN
) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def _make_sevadar(
    session: Session,
    centre_id: str,
    first_name: str = "Card",
    simsv1_sevadar_id: int = 4242,
) -> Sevadar:
    sangat = Sangat(
        centre_id=centre_id, first_name=first_name, last_name="Holder", gender=GenderEnum.FEMALE
    )
    session.add(sangat)
    session.flush()
    sd = Sevadar(
        sangat_id=sangat.id,
        status=SevadarStatus.ACTIVE,
        simsv1_sevadar_id=simsv1_sevadar_id,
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
            "comments": "first issue",
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["status"] == "DRAFT"
    assert body["card_code"] == "34242"
    assert body["qr_credential_id"]
    qr = session.get(QrCredential, body["qr_credential_id"])
    assert qr is not None
    assert qr.centre_id == centre.id
    assert qr.kind == QrCredentialKind.OPAQUE
    assert body["sevadar_first_name"] == "Card"
    assert any(e["event_type"] == "ISSUED" for e in body["events"])
    listed = authz_client.get(API, params={"centre_id": centre.id, "sevadar_id": sd.id})
    assert listed.status_code == 200, listed.text
    assert listed.json()["total"] == 1

    conflict = authz_client.post(API, json={"sevadar_id": sd.id})
    assert conflict.status_code == 409, conflict.text

    collision_sd = _make_sevadar(session, centre.id, "Collision")
    qr_count = len(session.exec(select(QrCredential)).all())
    collision = authz_client.post(API, json={"sevadar_id": collision_sd.id})
    assert collision.status_code == 409, collision.text
    assert collision.json()["detail"] == "Card code already exists."
    assert len(session.exec(select(QrCredential)).all()) == qr_count

    blank_qr_sd = _make_sevadar(session, centre.id, "BlankQr", simsv1_sevadar_id=4243)
    blank_qr = authz_client.post(
        API,
        json={"sevadar_id": blank_qr_sd.id, "qr_credential_id": ""},
    )
    assert blank_qr.status_code == 201, blank_qr.text
    assert blank_qr.json()["qr_credential_id"]


def test_national_scope_lists_all_centres_without_filters(authz_client, session: Session) -> None:
    """Issue 278: "All" centres with no filters must not build an empty WHERE."""
    mel = _make_centre(session, "MEL")
    syd = Centre(name="Centre SYD", code="SYD", state="NSW")
    session.add(syd)
    session.commit()
    issued: dict[str, str] = {}
    for centre, v1_id in ((mel, 5101), (syd, 5102)):
        admin = _make_user(session, f"idcard-admin-{centre.code.lower()}")
        _assign(session, admin, centre.id)
        authz_client.set_user(admin)
        sd = _make_sevadar(session, centre.id, centre.code, simsv1_sevadar_id=v1_id)
        created = authz_client.post(API, json={"sevadar_id": sd.id})
        assert created.status_code == 201, created.text
        issued[sd.id] = centre.id

    national = _make_user(session, "idcard-national")
    _assign(session, national, None, Role.NATIONAL_ADMIN)
    authz_client.set_user(national)

    listed = authz_client.get(API, params={"limit": 50, "offset": 0})
    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert body["total"] == 2
    assert {item["sevadar_id"]: item["centre_id"] for item in body["items"]} == issued


def test_generated_card_code_collision_is_database_wide(authz_client, session: Session) -> None:
    database_centre = _make_centre(session, "MEL")
    other_centre = Centre(name="Centre SYD", code="SYD", state="NSW")
    session.add(other_centre)
    session.commit()
    first_user = _make_user(session, "idcard-cross-centre-first")
    _assign(session, first_user, database_centre.id)
    first = _make_sevadar(session, database_centre.id, "First", simsv1_sevadar_id=4242)
    authz_client.set_user(first_user)
    first_response = authz_client.post(API, json={"sevadar_id": first.id})
    assert first_response.status_code == 201, first_response.text
    second_user = _make_user(session, "idcard-cross-centre-second")
    _assign(session, second_user, other_centre.id)
    second = _make_sevadar(session, other_centre.id, "Second", simsv1_sevadar_id=4242)
    authz_client.set_user(second_user)
    qr_count = len(session.exec(select(QrCredential)).all())
    card_count = len(session.exec(select(IdCard)).all())

    collision = authz_client.post(API, json={"sevadar_id": second.id})

    assert collision.status_code == 409, collision.text
    assert collision.json()["detail"] == "Card code already exists."
    assert len(session.exec(select(QrCredential)).all()) == qr_count
    assert len(session.exec(select(IdCard)).all()) == card_count


def test_issue_without_v1_identity_uses_human_reference_sequence(
    authz_client, session: Session
) -> None:
    centre = _make_centre(session, "MEL")
    user = _make_user(session, "idcard-human-ref")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sevadar = _make_sevadar(session, centre.id, "NoV1", simsv1_sevadar_id=None)

    response = authz_client.post(API, json={"sevadar_id": sevadar.id})

    assert response.status_code == 201, response.text
    assert response.json()["card_code"] == "3000001"


def test_distribution_handover_and_replace(authz_client, session: Session) -> None:
    centre = _make_centre(session, "SYD")
    user = _make_user(session, "idcard-ops")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sd = _make_sevadar(session, centre.id, "Handover")

    issued = authz_client.post(API, json={"sevadar_id": sd.id})
    assert issued.status_code == 201, issued.text
    card_id = issued.json()["id"]

    for to_status, payload in [
        ("PRINTED", {}),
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
    assert replaced.status_code == 409, replaced.text
    assert replaced.json()["detail"] == "Card code already exists."
    old = authz_client.get(f"{API}/{card_id}")
    assert old.json()["status"] == "ACTIVE"
    assert old.json()["replaced_by_id"] is None

    live = session.exec(select(IdCard).where(IdCard.active_key == sd.id)).all()
    assert len(live) == 1
    assert live[0].id == card_id


def test_revoke_requires_permission(authz_client, session: Session) -> None:
    centre = _make_centre(session, "BNE")
    admin = _make_user(session, "idcard-ca")
    coord = _make_user(session, "idcard-coord")
    _assign(session, admin, centre.id, Role.CENTRE_ADMIN)
    _assign(session, coord, centre.id, Role.COORDINATOR)
    sd = _make_sevadar(session, centre.id, "Revoke")

    authz_client.set_user(admin)
    issued = authz_client.post(API, json={"sevadar_id": sd.id})
    card_id = issued.json()["id"]
    for to_status in ("PRINTED",):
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

    issued = authz_client.post(API, json={"sevadar_id": sd.id})
    assert issued.status_code == 201, issued.text
    denied = authz_client.post(
        f"{API}/{issued.json()['id']}/transition",
        json={"to_status": "REVOKED"},
    )
    assert denied.status_code == 422, denied.text


def test_bulk_revoke_updates_register_rows(authz_client, session: Session) -> None:
    centre = _make_centre(session, "BULK")
    user = _make_user(session, "idcard-bulk")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    cards = []
    for simsv1_id, name in ((4242, "First"), (4243, "Second")):
        sevadar = _make_sevadar(session, centre.id, name, simsv1_sevadar_id=simsv1_id)
        response = authz_client.post(API, json={"sevadar_id": sevadar.id})
        assert response.status_code == 201, response.text
        cards.append(response.json()["id"])

    changed = authz_client.post(
        f"{API}/bulk-transition",
        json={
            "card_ids": cards,
            "to_status": "REVOKED",
            "reason": "Cards were not issued.",
        },
    )
    assert changed.status_code == 200, changed.text
    assert {item["status"] for item in changed.json()["items"]} == {"REVOKED"}

    listed = authz_client.get(API, params={"centre_id": centre.id, "status": "REVOKED"})
    assert listed.status_code == 200, listed.text
    assert listed.json()["total"] == 2
    assert {item["status"] for item in listed.json()["items"]} == {"REVOKED"}


def test_bulk_print_and_handover_require_write_without_revoke(
    authz_client,
    session: Session,
) -> None:
    centre = _make_centre(session, "BULK-WRITE")
    admin = _make_user(session, "idcard-bulk-admin")
    coordinator = _make_user(session, "idcard-bulk-coordinator")
    _assign(session, admin, centre.id, Role.CENTRE_ADMIN)
    _assign(session, coordinator, centre.id, Role.COORDINATOR)
    sevadar = _make_sevadar(session, centre.id, "Bulk handover")

    authz_client.set_user(admin)
    issued = authz_client.post(API, json={"sevadar_id": sevadar.id})
    assert issued.status_code == 201, issued.text
    card_id = issued.json()["id"]

    authz_client.set_user(coordinator)
    printed = authz_client.post(
        f"{API}/bulk-transition",
        json={
            "card_ids": [card_id],
            "to_status": "PRINTED",
            "reason": "Print completed.",
        },
    )
    assert printed.status_code == 200, printed.text
    assert printed.json()["items"][0]["status"] == "PRINTED"

    activated = authz_client.post(
        f"{API}/bulk-transition",
        json={
            "card_ids": [card_id],
            "to_status": "ACTIVE",
            "reason": "Handed to the sevadar.",
            "handover": {
                "handed_to": "OTHER",
                "handover_details": "Collected by family member",
            },
        },
    )
    assert activated.status_code == 200, activated.text
    active_card = activated.json()["items"][0]
    assert active_card["status"] == "ACTIVE"
    assert active_card["handed_to"] == "OTHER"
    assert active_card["handover_details"] == "Collected by family member"
    assert active_card["handed_over_at"] is not None

    revoke = authz_client.post(
        f"{API}/bulk-transition",
        json={
            "card_ids": [card_id],
            "to_status": "REVOKED",
            "reason": "Card lost.",
        },
    )
    assert revoke.status_code == 403, revoke.text
    unchanged = authz_client.get(f"{API}/{card_id}")
    assert unchanged.status_code == 200, unchanged.text
    assert unchanged.json()["status"] == "ACTIVE"
