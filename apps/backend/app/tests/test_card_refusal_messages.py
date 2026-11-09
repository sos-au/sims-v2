"""Plain refusal text: print, handover, revoke, bulk and QR reset."""

from __future__ import annotations

import pytest
from sqlmodel import Session

from app.models.id_card import IdCard, IdCardStatus
from app.models.role_enum import Role
from app.models.sevadar import SevadarStatus
from app.tests.card_helpers import make_sevadar_with_card
from app.tests.test_id_card_paper_print import (
    _assign,
    _make_centre,
    _make_sevadar_with_photo,
    _make_user,
)
from app.tests.test_id_cards_register import _make_centre as _register_centre
from app.tests.test_id_cards_register import _make_user as _register_user
from app.tests.test_qr_credentials import _make_centre as _qr_centre
from app.tests.test_qr_credentials import _make_sevadar as _qr_sevadar
from app.tests.test_qr_credentials import _make_user as _qr_user

API = "/api/v1/id-cards"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _admin(authz_client, session: Session, code: str):
    centre = _make_centre(session, code)
    user = _make_user(session, f"refusal-{code.lower()}")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    return centre


@pytest.mark.parametrize(
    ("endpoint", "action"),
    [("paper-print", "Print as PDF"), ("badgy-print", "Print for Badgy")],
)
def test_print_names_the_button_pressed_and_the_inactive_sevadar(
    authz_client, session: Session, endpoint: str, action: str
) -> None:
    centre = _admin(authz_client, session, "PNA")
    sevadar = _make_sevadar_with_photo(session, centre.id, "Paused")
    sevadar.status = SevadarStatus.ON_BREAK
    session.add(sevadar)
    session.commit()

    res = authz_client.post(
        f"{API}/{endpoint}", json={"centre_id": centre.id, "sevadar_ids": [sevadar.id]}
    )

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == (
        f"{action} cannot be completed because Paused Print (card {sevadar.card_id}) is "
        "not Active. Change Paused Print's status to Active on the profile, "
        "then try again."
    )


def test_print_without_photo_says_to_add_one(authz_client, session: Session) -> None:
    centre = _admin(authz_client, session, "PNP")
    sevadar = _make_sevadar_with_photo(session, centre.id, "Faceless", with_photo=False)

    res = authz_client.post(
        f"{API}/badgy-print", json={"centre_id": centre.id, "sevadar_ids": [sevadar.id]}
    )

    assert res.status_code == 422, res.text
    assert res.json()["detail"] == (
        f"Print for Badgy cannot be completed because Faceless Print (card {sevadar.card_id}) "
        "has no profile photo. Add a photo on the profile, or choose a placeholder photo, "
        "then try again."
    )


def test_print_of_two_bad_sevadars_lists_both(authz_client, session: Session) -> None:
    centre = _admin(authz_client, session, "PNB")
    first = _make_sevadar_with_photo(session, centre.id, "FirstBad", with_photo=False)
    second = _make_sevadar_with_photo(session, centre.id, "SecondBad", with_photo=False)

    res = authz_client.post(
        f"{API}/paper-print",
        json={"centre_id": centre.id, "sevadar_ids": [first.id, second.id]},
    )

    assert res.json()["detail"] == (
        "Print as PDF cannot be completed for 2 of the 2 selected cards. "
        f"FirstBad Print (card {first.card_id}): no profile photo. "
        f"SecondBad Print (card {second.card_id}): no profile photo. "
        "No cards were printed. Add photos on the profiles, or choose placeholder photos. "
        "Then try again."
    )


def test_print_for_another_centre_names_that_centre(authz_client, session: Session) -> None:
    mine = _admin(authz_client, session, "PNC")
    other = _make_centre(session, "SYD")
    other.name = "Sydney"
    session.add(other)
    session.commit()
    sevadar = _make_sevadar_with_photo(session, other.id, "Elsewhere")

    res = authz_client.post(
        f"{API}/paper-print", json={"centre_id": mine.id, "sevadar_ids": [sevadar.id]}
    )

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == (
        "Print as PDF cannot be completed because Elsewhere Print's card belongs to another "
        "centre (Sydney). Switch to that centre, then try again."
    )


def test_handover_of_unprinted_card_says_to_print_first(authz_client, session: Session) -> None:
    centre = _admin(authz_client, session, "HND")
    _, card = make_sevadar_with_card(session, centre, first_name="Early")
    sevadar_card_id = _card_id(session, card)

    res = authz_client.post(
        f"{API}/{card.id}/transition",
        json={"to_status": "ACTIVE", "handover": {"handed_to": "SELF"}},
    )

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == (
        f"Given to sevadar cannot be completed because Early Holder's card "
        f"(card {sevadar_card_id}) is Not printed, and a card must be Printed before it is "
        "handed over. Mark the card printed first, then try again."
    )


def _card_id(session: Session, card: IdCard) -> str:
    from app.models.sevadar import Sevadar

    sevadar = session.get(Sevadar, card.sevadar_id)
    assert sevadar is not None and sevadar.card_id is not None
    return sevadar.card_id


def test_handover_without_details_and_revoke_without_reason(authz_client, session: Session) -> None:
    centre = _admin(authz_client, session, "HNB")
    _, card = make_sevadar_with_card(session, centre, first_name="Detail")
    authz_client.post(
        f"{API}/{card.id}/transition", json={"to_status": "PRINTED", "print_format": "PDF"}
    )

    missing = authz_client.post(f"{API}/{card.id}/transition", json={"to_status": "ACTIVE"})
    other = authz_client.post(
        f"{API}/{card.id}/transition",
        json={"to_status": "ACTIVE", "handover": {"handed_to": "OTHER"}},
    )
    no_reason = authz_client.post(f"{API}/{card.id}/transition", json={"to_status": "REVOKED"})

    assert missing.json()["detail"] == (
        "Given to sevadar cannot be completed because it is not recorded who received the "
        "card. Choose who received the card, then try again."
    )
    assert other.json()["detail"] == (
        "Given to sevadar cannot be completed because the card was given to Other but nobody "
        "was named. Type who received the card, then try again."
    )
    assert no_reason.json()["detail"] == (
        "Revoke card cannot be completed because no reason was typed. "
        "Type the reason for revoking the card, then try again."
    )


def test_revoke_without_permission_and_bulk_revoke_of_closed_card(
    authz_client, session: Session
) -> None:
    centre = _register_centre(session, "RVK")
    coord = _register_user(session, "refusal-coord")
    _assign(session, coord, centre.id, Role.COORDINATOR)
    admin = _make_user(session, "refusal-rvk-admin")
    _assign(session, admin, centre.id)
    _, open_card = make_sevadar_with_card(
        session, centre, first_name="Open", simsv1_sevadar_id=7001
    )
    _, closed = make_sevadar_with_card(session, centre, first_name="Shut", simsv1_sevadar_id=7002)
    closed.status = IdCardStatus.LOST
    closed.active_key = None
    session.add(closed)
    session.commit()

    authz_client.set_user(coord)
    denied = authz_client.post(
        f"{API}/{open_card.id}/transition", json={"to_status": "REVOKED", "reason": "x"}
    )
    assert denied.status_code == 403, denied.text
    assert denied.json()["detail"] == (
        "Revoke card cannot be completed because your role does not allow revoking cards. "
        "Ask the system administrator to let your role revoke cards, then try again."
    )

    authz_client.set_user(admin)
    bulk = authz_client.post(
        f"{API}/bulk-transition",
        json={"card_ids": [open_card.id, closed.id], "to_status": "REVOKED", "reason": "x"},
    )
    assert bulk.status_code == 409, bulk.text
    assert bulk.json()["detail"] == (
        "Revoke card cannot be completed for 1 of the 2 selected cards. "
        f"Shut Holder (card {_card_id(session, closed)}): Lost. No cards were changed. "
        "Remove these cards from your selection. Then try again."
    )


def test_bulk_handover_of_unprinted_card_uses_the_button_name(
    authz_client, session: Session
) -> None:
    centre = _admin(authz_client, session, "BHD")
    _, card = make_sevadar_with_card(session, centre, first_name="Early")

    res = authz_client.post(
        f"{API}/bulk-transition",
        json={"card_ids": [card.id], "to_status": "ACTIVE", "handover": {"handed_to": "SELF"}},
    )

    assert res.status_code == 409, res.text
    assert res.json()["detail"].startswith("Given to sevadar cannot be completed")
    assert "Record handover" not in res.json()["detail"]


def test_missing_card_says_it_no_longer_exists(authz_client, session: Session) -> None:
    _admin(authz_client, session, "NFD")

    shown = authz_client.get(f"{API}/no-such-card")
    changed = authz_client.post(
        f"{API}/no-such-card/transition", json={"to_status": "PRINTED", "print_format": "PDF"}
    )

    assert shown.status_code == 404
    assert shown.json()["detail"] == (
        "The ID card cannot be shown because it no longer exists. Refresh the page."
    )
    assert changed.status_code == 404
    assert changed.json()["detail"] == shown.json()["detail"]


def test_qr_undo_with_nothing_to_restore(authz_client, session: Session) -> None:
    centre = _qr_centre(session, "QRU")
    sevadar = _qr_sevadar(session, centre.id)
    authz_client.set_user(_qr_user(session, "qr-undo", centre.id))

    res = authz_client.post(f"/api/v1/sevadars/{sevadar.id}/qr-code/revert")

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == (
        "Undo QR reset cannot be completed because QR Kaur's QR code has not been reset "
        "since it was last changed, so there is nothing to undo."
    )


def test_qr_reset_for_missing_sevadar(authz_client, session: Session) -> None:
    centre = _qr_centre(session, "QRM")
    authz_client.set_user(_qr_user(session, "qr-missing", centre.id))

    res = authz_client.post(
        "/api/v1/sevadars/no-such-sevadar/qr-code/regenerate", json={"reason_code": "CARD_LOST"}
    )

    assert res.status_code == 404, res.text
    assert res.json()["detail"] == (
        "Reset QR code cannot be completed because the sevadar no longer exists. "
        "Refresh the page, then try again."
    )


def test_print_one_failing_card_among_many_uses_the_list_wording(
    authz_client, session: Session
) -> None:
    centre = _admin(authz_client, session, "PNM")
    good = _make_sevadar_with_photo(session, centre.id, "Fine")
    paused = _make_sevadar_with_photo(session, centre.id, "Paused")
    paused.status = SevadarStatus.ON_BREAK
    session.add(paused)
    session.commit()

    res = authz_client.post(
        f"{API}/paper-print",
        json={"centre_id": centre.id, "sevadar_ids": [good.id, paused.id]},
    )

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == (
        "Print as PDF cannot be completed for 1 of the 2 selected cards. "
        f"Paused Print (card {paused.card_id}): not Active. No cards were printed. "
        "Remove these cards from your selection. Then try again."
    )


def test_single_card_missing_says_this_card(authz_client, session: Session) -> None:
    _admin(authz_client, session, "NF1")

    res = authz_client.post(
        f"{API}/bulk-transition",
        json={"card_ids": ["no-such-card"], "to_status": "PRINTED", "print_format": "PDF"},
    )

    assert res.status_code == 404, res.text
    assert res.json()["detail"] == (
        "Mark printed cannot be completed because this ID card no longer exists. "
        "Refresh the page, then try again."
    )
