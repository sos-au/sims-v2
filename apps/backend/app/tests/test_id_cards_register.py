"""Physical ID-card register — list, transition, handover (Plan 08 Package 2a)."""

from __future__ import annotations

import pytest
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.database_centre import DatabaseCentre
from app.models.id_card import IdCard, IdCardStatus
from app.models.role_enum import Role
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.tests.card_helpers import make_sevadar_with_card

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


def test_new_profile_card_is_listed_and_live(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sd, card = make_sevadar_with_card(session, centre)

    detail = authz_client.get(f"{API}/{card.id}")
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["status"] == "DRAFT"
    assert body["card_id"] == sd.card_id
    assert "card_code" not in body
    assert "simsv1_card_id" not in body
    assert body["sevadar_first_name"] == "Card"
    assert [e["event_type"] for e in body["events"]] == ["ISSUED"]
    listed = authz_client.get(API, params={"centre_id": centre.id, "sevadar_id": sd.id})
    assert listed.status_code == 200, listed.text
    assert listed.json()["total"] == 1
    live = session.exec(select(IdCard).where(IdCard.active_key == sd.id)).all()
    assert [c.id for c in live] == [card.id]


def test_list_search_matches_new_card_id(authz_client, session: Session) -> None:
    centre = _make_centre(session, "SRC")
    user = _make_user(session, "card-search-admin")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sd, card = make_sevadar_with_card(session, centre, simsv1_sevadar_id=None)
    sd.card_id = "3000425"
    session.add(sd)
    session.commit()

    resp = authz_client.get(API, params={"centre_id": centre.id, "q": "3000425"})

    assert resp.status_code == 200, resp.text
    assert [item["id"] for item in resp.json()["items"]] == [card.id]
    assert resp.json()["items"][0]["card_id"] == "3000425"


def test_list_search_ignores_idc_alias_of_v1_sevadar_id(authz_client, session: Session) -> None:
    centre = _make_centre(session, "ALI")
    user = _make_user(session, "card-alias-admin")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    make_sevadar_with_card(session, centre, simsv1_sevadar_id=4242)

    resp = authz_client.get(API, params={"centre_id": centre.id, "q": "IDC-4242"})

    assert resp.status_code == 200, resp.text
    assert resp.json()["items"] == []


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
        sd, _ = make_sevadar_with_card(
            session, centre, first_name=centre.code, simsv1_sevadar_id=v1_id
        )
        issued[sd.id] = centre.id

    national = _make_user(session, "idcard-national")
    _assign(session, national, None, Role.NATIONAL_ADMIN)
    authz_client.set_user(national)

    listed = authz_client.get(API, params={"limit": 50, "offset": 0})
    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert body["total"] == 2
    assert {item["sevadar_id"]: item["centre_id"] for item in body["items"]} == issued


def test_profile_without_v1_identity_uses_human_reference_sequence(session: Session) -> None:
    centre = _make_centre(session, "MEL")

    sevadar, _ = make_sevadar_with_card(session, centre, first_name="NoV1", simsv1_sevadar_id=None)

    assert sevadar.card_id == "3000001"


def test_distribution_and_handover(authz_client, session: Session) -> None:
    centre = _make_centre(session, "SYD")
    user = _make_user(session, "idcard-ops")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sd, card = make_sevadar_with_card(session, centre, first_name="Handover")
    card_id = card.id

    steps: list[tuple[str, dict[str, object]]] = [
        ("PRINTED", {"print_format": "PDF"}),
        (
            "ACTIVE",
            {
                "handover": {"handed_to": "SELF"},
            },
        ),
    ]
    for to_status, payload in steps:
        res = authz_client.post(
            f"{API}/{card_id}/transition",
            json={"to_status": to_status, **payload},
        )
        assert res.status_code == 200, f"{to_status}: {res.text}"
        assert res.json()["status"] == to_status

    active = authz_client.get(f"{API}/{card_id}")
    assert active.json()["handed_to"] == "SELF"
    assert active.json()["handed_over_at"] is not None

    live = session.exec(select(IdCard).where(IdCard.active_key == sd.id)).all()
    assert len(live) == 1
    assert live[0].id == card_id


def test_revoke_requires_permission(authz_client, session: Session) -> None:
    centre = _make_centre(session, "BNE")
    admin = _make_user(session, "idcard-ca")
    coord = _make_user(session, "idcard-coord")
    _assign(session, admin, centre.id, Role.CENTRE_ADMIN)
    _assign(session, coord, centre.id, Role.COORDINATOR)
    _, card = make_sevadar_with_card(session, centre, first_name="Revoke")
    card_id = card.id

    authz_client.set_user(admin)
    for to_status in ("PRINTED",):
        authz_client.post(
            f"{API}/{card_id}/transition", json={"to_status": to_status, "print_format": "PDF"}
        )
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
    _, card = make_sevadar_with_card(session, centre, first_name="Reason")

    denied = authz_client.post(
        f"{API}/{card.id}/transition",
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
        _, card = make_sevadar_with_card(
            session, centre, first_name=name, simsv1_sevadar_id=simsv1_id
        )
        cards.append(card.id)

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
    _, card = make_sevadar_with_card(session, centre, first_name="Bulk handover")
    card_id = card.id

    authz_client.set_user(coordinator)
    printed = authz_client.post(
        f"{API}/bulk-transition",
        json={
            "card_ids": [card_id],
            "to_status": "PRINTED",
            "print_format": "PDF",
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
