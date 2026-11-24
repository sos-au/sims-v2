"""Revoke, reinstate and issue a new card."""

from __future__ import annotations

import pytest
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.id_card import IdCard, IdCardEvent, IdCardEventType, IdCardStatus
from app.models.qr_credential import QrCredential, QrCredentialStatus
from app.models.role_enum import permission_id
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import RolePermission, UserCentreRole
from app.services.qr_credentials import has_revertible_qr_credential, issue_qr_credential
from app.tests.card_helpers import make_sevadar_with_card
from app.tests.test_card_permissions import _user_with_codes
from app.tests.test_id_card_paper_print import _make_centre as _print_centre
from app.tests.test_id_card_paper_print import _make_sevadar_with_photo
from app.tests.test_id_cards_register import _assign
from app.tests.test_id_cards_register import _make_centre as _register_centre
from app.tests.test_id_cards_register import _make_user as _register_user
from app.tests.test_qr_credentials import _make_centre as _qr_centre

API = "/api/v1/id-cards"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _setup(
    authz_client, session: Session, code: str
) -> tuple[Centre, Sevadar, IdCard, QrCredential]:
    centre = _register_centre(session, code)
    user = _register_user(session, f"revoke-{code.lower()}")
    _assign(session, user, centre.id)
    sevadar, card = make_sevadar_with_card(session, centre, simsv1_sevadar_id=None)
    credential = issue_qr_credential(
        session, sevadar_id=sevadar.id, centre_id=centre.id, actor_id=user.id
    ).credential
    card.qr_credential_id = credential.id
    session.add(card)
    session.commit()
    authz_client.set_user(user)
    return centre, sevadar, card, credential


def _revoke(authz_client, card: IdCard, reason: str = "Lost at the gate"):
    return authz_client.post(
        f"{API}/{card.id}/transition", json={"to_status": "REVOKED", "reason": reason}
    )


def _reinstate(authz_client, card: IdCard, reason: str = "Revoked by mistake"):
    return authz_client.post(f"{API}/{card.id}/reinstate", json={"reason": reason})


def _issue_new(authz_client, card: IdCard, reason: str = "Sevadar needs a card"):
    return authz_client.post(f"{API}/{card.id}/issue-new", json={"reason": reason})


def _fresh(session: Session, model, key: str):
    session.expire_all()
    found = session.get(model, key)
    assert found is not None
    return found


def _events(session: Session, card_id: str, event_type: IdCardEventType) -> list[IdCardEvent]:
    session.expire_all()
    return list(
        session.exec(
            select(IdCardEvent).where(
                IdCardEvent.id_card_id == card_id, IdCardEvent.event_type == event_type
            )
        ).all()
    )


def _audit_actions(session: Session, entity_id: str) -> set[str]:
    return {
        row.action
        for row in session.exec(select(AuditLog).where(AuditLog.entity_id == entity_id)).all()
    }


def _audit_reason(session: Session, entity_id: str, action: str) -> str | None:
    session.expire_all()
    row = session.exec(
        select(AuditLog).where(AuditLog.entity_id == entity_id, AuditLog.action == action)
    ).one()
    return row.reason


def _assert_blocked_matches_route(authz_client, card: IdCard) -> None:
    """The screen text must equal what each route refuses with; None means the route works."""
    detail = authz_client.get(f"{API}/{card.id}").json()
    for route, field, flag in (
        ("reinstate", "reinstate_blocked_reason", "can_reinstate"),
        ("issue-new", "issue_new_blocked_reason", "can_issue_new"),
    ):
        res = authz_client.post(f"{API}/{card.id}/{route}", json={"reason": "Check"})
        assert res.status_code == 409, res.text
        assert detail[field] == res.json()["detail"]
        assert detail[flag] is False


def _set_status(session: Session, card: IdCard, new_status: IdCardStatus) -> None:
    card.status = new_status
    session.add(card)
    session.commit()


@pytest.mark.parametrize("start", [IdCardStatus.DRAFT, IdCardStatus.PRINTED, IdCardStatus.ACTIVE])
def test_revoke_then_reinstate_restores_same_code_and_status(
    authz_client, session: Session, start: IdCardStatus
) -> None:
    _, _, card, credential = _setup(authz_client, session, f"RV{start.value[:2]}")
    _set_status(session, card, start)
    assert _revoke(authz_client, card).status_code == 200
    revoked = _events(session, card.id, IdCardEventType.REVOKED)
    assert [event.from_status for event in revoked] == [start.value]
    assert _fresh(session, QrCredential, credential.id).status == QrCredentialStatus.REVOKED

    res = _reinstate(authz_client, card)

    assert res.status_code == 200, res.text
    assert res.json()["status"] == start.value
    row = _fresh(session, IdCard, card.id)
    assert row.status == start
    assert row.active_key == row.sevadar_id
    restored = _fresh(session, QrCredential, credential.id)
    assert restored.status == QrCredentialStatus.ACTIVE
    assert restored.revoked_at is None
    events = _events(session, card.id, IdCardEventType.REINSTATED)
    assert [(event.reason, event.from_status) for event in events] == [
        ("Revoked by mistake", "REVOKED")
    ]
    assert {"id_card.revoke", "id_card.reinstate"} <= _audit_actions(session, card.id)


def test_bulk_revoke_records_from_status(authz_client, session: Session) -> None:
    _, _, card, _ = _setup(authz_client, session, "RVB")
    _set_status(session, card, IdCardStatus.PRINTED)

    res = authz_client.post(
        f"{API}/bulk-transition",
        json={"card_ids": [card.id], "to_status": "REVOKED", "reason": "Cleared out"},
    )

    assert res.status_code == 200, res.text
    revoked = _events(session, card.id, IdCardEventType.REVOKED)
    assert [event.from_status for event in revoked] == ["PRINTED"]


@pytest.mark.parametrize(
    ("route", "action"), [("reinstate", "Reinstate card"), ("issue-new", "Issue new card")]
)
def test_reinstate_and_issue_new_need_an_active_sevadar(
    authz_client, session: Session, route: str, action: str
) -> None:
    _, sevadar, card, _ = _setup(authz_client, session, f"RA{route[:2].upper()}")
    assert _revoke(authz_client, card).status_code == 200
    sevadar.status = SevadarStatus.ON_BREAK
    session.add(sevadar)
    session.commit()

    res = authz_client.post(f"{API}/{card.id}/{route}", json={"reason": "Because"})
    detail = authz_client.get(f"{API}/{card.id}").json()

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == (
        f"{action} cannot be completed because Card Holder (card {sevadar.card_id}) is not "
        "Active. Change Card Holder's sevadar status to Active on the profile, then try again."
    )
    assert (detail["can_reinstate"], detail["can_issue_new"]) == (False, False)
    assert _fresh(session, IdCard, card.id).status == IdCardStatus.REVOKED


def test_revoke_works_for_a_sevadar_who_is_not_active(authz_client, session: Session) -> None:
    _, sevadar, card, _ = _setup(authz_client, session, "RVI")
    sevadar.status = SevadarStatus.ON_BREAK
    session.add(sevadar)
    session.commit()

    assert _revoke(authz_client, card).status_code == 200


def test_reinstate_refused_after_new_card(authz_client, session: Session) -> None:
    _, sevadar, card, _ = _setup(authz_client, session, "RVN")
    assert _revoke(authz_client, card).status_code == 200
    assert _issue_new(authz_client, card).status_code == 200

    res = _reinstate(authz_client, card)

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == (
        f"Reinstate card cannot be completed because Card Holder already has a newer card "
        f"(card {sevadar.card_id}). Open Card Holder's profile to see the newer card."
    )


def test_reinstate_refused_when_sevadar_has_a_live_card(authz_client, session: Session) -> None:
    _, sevadar, card, _ = _setup(authz_client, session, "RVL")
    assert _revoke(authz_client, card).status_code == 200
    session.add(
        IdCard(
            centre_id=card.centre_id,
            sevadar_id=sevadar.id,
            status=IdCardStatus.DRAFT,
            issued_at=card.issued_at,
            active_key=sevadar.id,
        )
    )
    session.commit()

    res = _reinstate(authz_client, card)

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == (
        f"Reinstate card cannot be completed because Card Holder already has a current card "
        f"(card {sevadar.card_id}). Open Card Holder's profile to see the current card."
    )
    assert _fresh(session, IdCard, card.id).status == IdCardStatus.REVOKED


def test_old_revoke_offers_only_issue_new(authz_client, session: Session) -> None:
    _, sevadar, card, _ = _setup(authz_client, session, "RVO")
    assert _revoke(authz_client, card).status_code == 200
    for event in _events(session, card.id, IdCardEventType.REVOKED):
        event.from_status = None
        session.add(event)
    session.commit()

    detail = authz_client.get(f"{API}/{card.id}").json()
    res = _reinstate(authz_client, card)

    assert (detail["can_reinstate"], detail["can_issue_new"]) == (False, True)
    assert res.status_code == 409, res.text
    assert res.json()["detail"] == (
        f"Reinstate card cannot be completed because Card Holder's card (card {sevadar.card_id}) "
        "was revoked before SIMS recorded its earlier status. Choose Issue new card instead."
    )
    assert _issue_new(authz_client, card).status_code == 200


def test_reinstate_refused_when_the_code_is_not_revoked(authz_client, session: Session) -> None:
    _, sevadar, card, credential = _setup(authz_client, session, "RVC")
    assert _revoke(authz_client, card).status_code == 200
    credential = _fresh(session, QrCredential, credential.id)
    credential.status = QrCredentialStatus.REPLACED
    session.add(credential)
    session.commit()

    res = _reinstate(authz_client, card)

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == (
        f"Reinstate card cannot be completed because Card Holder's card (card {sevadar.card_id}) "
        "has no QR code that can be turned back on. Open Card Holder's profile and choose "
        "Issue new card instead."
    )


def test_reinstate_refused_for_a_card_that_is_not_revoked(authz_client, session: Session) -> None:
    _, sevadar, card, _ = _setup(authz_client, session, "RVR")

    res = _reinstate(authz_client, card)

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == (
        f"Reinstate card cannot be completed because Card Holder's card (card {sevadar.card_id}) "
        "is Not printed, so it is not revoked. Open Card Holder's profile to see the current "
        "card, then try again."
    )


def test_old_returned_row_can_issue_new(authz_client, session: Session) -> None:
    _, _, card, credential = _setup(authz_client, session, "RVT")
    card.status = IdCardStatus.RETURNED
    card.active_key = None
    session.add(card)
    session.commit()

    detail = authz_client.get(f"{API}/{card.id}").json()
    res = _issue_new(authz_client, card)

    assert (detail["can_reinstate"], detail["can_issue_new"]) == (False, True)
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "DRAFT"
    assert res.json()["replaces_id"] == card.id
    old = _fresh(session, IdCard, card.id)
    new = _fresh(session, IdCard, res.json()["id"])
    assert old.status == IdCardStatus.RETURNED
    assert (old.replaced_by_id, new.replaces_id) == (new.id, old.id)
    assert credential.id != res.json()["qr_credential_id"]
    for row in (old, new):
        assert len(_events(session, row.id, IdCardEventType.NEW_CARD_ISSUED)) == 1


def test_issue_new_keeps_card_id_and_makes_new_code(authz_client, session: Session) -> None:
    centre, sevadar, card, credential = _setup(authz_client, session, "RVK")
    assert _revoke(authz_client, card).status_code == 200

    res = _issue_new(authz_client, card)

    assert res.status_code == 200, res.text
    body = res.json()
    new = _fresh(session, IdCard, body["id"])
    old = _fresh(session, IdCard, card.id)
    assert (new.status, new.centre_id, new.active_key) == (
        IdCardStatus.DRAFT,
        centre.id,
        sevadar.id,
    )
    assert (old.replaced_by_id, new.replaces_id) == (new.id, old.id)
    assert old.status == IdCardStatus.REVOKED and old.active_key is None
    assert body["card_id"] == sevadar.card_id == _fresh(session, Sevadar, sevadar.id).card_id
    code = _fresh(session, QrCredential, new.qr_credential_id or "")
    assert code.id != credential.id and code.status == QrCredentialStatus.ACTIVE
    for row in (old, new):
        events = _events(session, row.id, IdCardEventType.NEW_CARD_ISSUED)
        assert [event.reason for event in events] == ["Sevadar needs a card"]
    assert [e.from_status for e in _events(session, old.id, IdCardEventType.REVOKED)] == ["DRAFT"]
    assert [e.from_status for e in _events(session, old.id, IdCardEventType.NEW_CARD_ISSUED)] == [
        "REVOKED"
    ]
    assert "id_card.issue_new" in _audit_actions(session, old.id)


def test_issue_new_refused_while_the_card_is_current(authz_client, session: Session) -> None:
    _, sevadar, card, _ = _setup(authz_client, session, "RVP")
    _set_status(session, card, IdCardStatus.PRINTED)

    res = _issue_new(authz_client, card)

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == (
        f"Issue new card cannot be completed because Card Holder's card (card {sevadar.card_id}) "
        "is Printed, so it is still the current card. Revoke the card first, then try again."
    )
    assert authz_client.get(f"{API}/{card.id}").json()["can_issue_new"] is False


def test_issue_new_refused_after_a_new_card_exists(authz_client, session: Session) -> None:
    _, sevadar, card, _ = _setup(authz_client, session, "RVD")
    assert _revoke(authz_client, card).status_code == 200
    assert _issue_new(authz_client, card).status_code == 200

    res = _issue_new(authz_client, card)

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == (
        "Issue new card cannot be completed because Card Holder already has a newer card "
        f"(card {sevadar.card_id}). Open Card Holder's profile to see the newer card."
    )


def test_flags_show_what_the_buttons_may_do(authz_client, session: Session) -> None:
    _, sevadar, card, _ = _setup(authz_client, session, "RVF")
    live = authz_client.get(f"{API}/{card.id}").json()
    assert (live["can_reinstate"], live["can_issue_new"]) == (False, False)
    assert _revoke(authz_client, card).status_code == 200

    detail = authz_client.get(f"{API}/{card.id}").json()
    listed = authz_client.get(API, params={"sevadar_id": sevadar.id, "status": "REVOKED"}).json()

    assert (detail["can_reinstate"], detail["can_issue_new"]) == (True, True)
    assert [(i["can_reinstate"], i["can_issue_new"]) for i in listed["items"]] == [(True, True)]
    assert _issue_new(authz_client, card).status_code == 200
    after = authz_client.get(f"{API}/{card.id}").json()
    assert (after["can_reinstate"], after["can_issue_new"]) == (False, False)


def test_undo_qr_reset_after_issue_new_has_nothing_to_undo(authz_client, session: Session) -> None:
    _, sevadar, card, _ = _setup(authz_client, session, "RVU")
    assert _revoke(authz_client, card).status_code == 200
    assert _issue_new(authz_client, card).status_code == 200

    res = authz_client.post(
        f"/api/v1/sevadars/{sevadar.id}/qr-code/revert", json={"confirm_cancel_printed": True}
    )

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == (
        "Undo QR reset cannot be completed because Card Holder's QR code has not been reset "
        "since it was last changed, so there is nothing to undo."
    )


def test_print_of_revoked_card_is_refused(authz_client, session: Session) -> None:
    centre = _print_centre(session, "RVX")
    user = _register_user(session, "revoke-print")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sevadar = _make_sevadar_with_photo(session, centre.id, "Revoked")
    card = session.exec(select(IdCard).where(IdCard.sevadar_id == sevadar.id)).one()
    assert _revoke(authz_client, card).status_code == 200

    res = authz_client.post(
        f"{API}/paper-print", json={"centre_id": centre.id, "sevadar_ids": [sevadar.id]}
    )

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == (
        "Print as PDF cannot be completed because Revoked Print's card "
        f"(card {sevadar.card_id}) is Revoked. Open Revoked Print's profile and choose "
        "Reinstate card or Issue new card, then try again."
    )


def test_replace_and_direct_qr_revoke_routes_are_gone(authz_client, session: Session) -> None:
    _, sevadar, card, _ = _setup(authz_client, session, "RVG")

    replace = authz_client.post(f"{API}/{card.id}/replace", json={})
    revoke = authz_client.post(
        f"/api/v1/qr-credentials/{sevadar.id}/revoke", json={"reason": "card_retired"}
    )

    assert replace.status_code in (404, 405)
    assert revoke.status_code in (404, 405)


@pytest.mark.parametrize("route", ["reinstate", "issue-new"])
def test_lifecycle_routes_need_revoke_permission_at_card_centre(
    authz_client, session: Session, route: str
) -> None:
    _, _, card, _ = _setup(authz_client, session, f"RP{route[:2].upper()}")
    assert _revoke(authz_client, card).status_code == 200
    writer, _ = _user_with_codes(session, f"writer-{route}", {"id_cards.write"})
    other = _qr_centre(session, f"OT{route[:2].upper()}")
    outsider = _register_user(session, f"outsider-{route}")
    _assign(session, outsider, other.id)

    for user in (writer, outsider):
        authz_client.set_user(user)
        res = authz_client.post(f"{API}/{card.id}/{route}", json={"reason": "Because"})
        assert res.status_code == 403, res.text

    assert _fresh(session, IdCard, card.id).status == IdCardStatus.REVOKED


@pytest.mark.parametrize("route", ["reinstate", "issue-new"])
@pytest.mark.parametrize("body", [{}, {"reason": ""}, {"reason": "   "}, {"reason": "x" * 501}])
def test_lifecycle_routes_need_a_reason(
    authz_client, session: Session, route: str, body: dict[str, str]
) -> None:
    _, _, card, _ = _setup(authz_client, session, f"RQ{route[:2].upper()}")
    assert _revoke(authz_client, card).status_code == 200

    res = authz_client.post(f"{API}/{card.id}/{route}", json=body)

    assert res.status_code == 422, res.text


@pytest.mark.parametrize("route", ["reinstate", "issue-new"])
def test_lifecycle_routes_name_the_action_for_a_missing_card(
    authz_client, session: Session, route: str
) -> None:
    _setup(authz_client, session, f"RM{route[:2].upper()}")
    action = "Reinstate card" if route == "reinstate" else "Issue new card"

    res = authz_client.post(f"{API}/no-such-card/{route}", json={"reason": "Because"})

    assert res.status_code == 404, res.text
    assert res.json()["detail"] == (
        f"{action} cannot be completed because this ID card no longer exists. "
        "Refresh the page, then try again."
    )


def _revoked_code(session: Session, credential: QrCredential, reason: str) -> QrCredential:
    code = _fresh(session, QrCredential, credential.id)
    code.revocation_reason = reason  # type: ignore[assignment]
    session.add(code)
    session.commit()
    return code


def test_reinstate_refused_when_code_was_turned_off_for_another_reason(
    authz_client, session: Session
) -> None:
    _, sevadar, card, credential = _setup(authz_client, session, "RVS")
    assert _revoke(authz_client, card).status_code == 200
    _revoked_code(session, credential, "compromised")

    res = _reinstate(authz_client, card)
    detail = authz_client.get(f"{API}/{card.id}").json()

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == (
        f"Reinstate card cannot be completed because the QR code on Card Holder's card "
        f"(card {sevadar.card_id}) was turned off for a reason other than revoking the card. "
        "Open Card Holder's profile and choose Issue new card instead."
    )
    assert (detail["can_reinstate"], detail["can_issue_new"]) == (False, True)


def test_reinstate_refused_when_card_has_no_qr_code(authz_client, session: Session) -> None:
    _, sevadar, card, _ = _setup(authz_client, session, "RVZ")
    assert _revoke(authz_client, card).status_code == 200
    row = _fresh(session, IdCard, card.id)
    row.qr_credential_id = None
    session.add(row)
    session.commit()

    res = _reinstate(authz_client, card)

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == (
        f"Reinstate card cannot be completed because Card Holder's card (card {sevadar.card_id}) "
        "has no QR code that can be turned back on. Open Card Holder's profile and choose "
        "Issue new card instead."
    )
    assert authz_client.get(f"{API}/{card.id}").json()["can_reinstate"] is False


def test_reinstate_refused_when_another_qr_code_is_working(authz_client, session: Session) -> None:
    centre, sevadar, card, _ = _setup(authz_client, session, "RVW")
    assert _revoke(authz_client, card).status_code == 200
    actor_id = _events(session, card.id, IdCardEventType.REVOKED)[0].actor_user_id
    issue_qr_credential(session, sevadar_id=sevadar.id, centre_id=centre.id, actor_id=actor_id)
    session.commit()

    res = _reinstate(authz_client, card)

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == (
        f"Reinstate card cannot be completed because Card Holder (card {sevadar.card_id}) "
        "already has a different working QR code. Open Card Holder's profile and choose "
        "Issue new card instead."
    )
    assert authz_client.get(f"{API}/{card.id}").json()["can_reinstate"] is False


def test_second_revoke_then_reinstate_uses_the_latest_status(
    authz_client, session: Session
) -> None:
    _, _, card, _ = _setup(authz_client, session, "RVT2")
    assert _revoke(authz_client, card).status_code == 200
    assert _reinstate(authz_client, card).status_code == 200
    _set_status(session, _fresh(session, IdCard, card.id), IdCardStatus.PRINTED)
    assert _revoke(authz_client, card).status_code == 200

    res = _reinstate(authz_client, card)

    assert res.status_code == 200, res.text
    assert res.json()["status"] == "PRINTED"


def test_issue_new_turns_off_a_leftover_code_and_offers_no_undo(
    authz_client, session: Session
) -> None:
    centre, sevadar, card, credential = _setup(authz_client, session, "RVQ")
    card.status = IdCardStatus.RETURNED
    card.active_key = None
    session.add(card)
    session.commit()
    assert _fresh(session, QrCredential, credential.id).status == QrCredentialStatus.ACTIVE

    res = _issue_new(authz_client, card)

    assert res.status_code == 200, res.text
    old_code = _fresh(session, QrCredential, credential.id)
    new_code = _fresh(session, QrCredential, res.json()["qr_credential_id"])
    assert old_code.status == QrCredentialStatus.REVOKED
    assert new_code.replacement_for_id is None
    assert has_revertible_qr_credential(session, sevadar.id) is False


def test_revoke_permission_must_hold_at_the_card_centre(authz_client, session: Session) -> None:
    centre, _, card, _ = _setup(authz_client, session, "RVH")
    assert _revoke(authz_client, card).status_code == 200
    home = _qr_centre(session, "RHA")
    user = _register_user(session, "split-permissions")
    _assign(session, user, home.id)
    role = RoleModel(name="write-only-split", label="Write only", owner_centre_id=centre.id)
    session.add(role)
    session.commit()
    session.add(RolePermission(role_id=role.id, permission_id=permission_id("id_cards.write")))
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre.id))
    session.commit()
    authz_client.set_user(user)

    for route, action in (("reinstate", "Reinstate card"), ("issue-new", "Issue new card")):
        res = authz_client.post(f"{API}/{card.id}/{route}", json={"reason": "Because"})
        assert res.status_code == 403, res.text
        assert res.json()["detail"] == (
            f"{action} cannot be completed because your role does not allow revoking, "
            "reinstating or reissuing cards. Ask the system administrator to let your role "
            "do this, then try again."
        )


def test_audit_rows_hold_the_typed_reasons(authz_client, session: Session) -> None:
    _, _, card, _ = _setup(authz_client, session, "RVY")
    assert _revoke(authz_client, card, "  Lost at the gate  ").status_code == 200
    assert _audit_reason(session, card.id, "id_card.revoke") == "Lost at the gate"
    assert _reinstate(authz_client, card, " Found again ").status_code == 200
    assert _audit_reason(session, card.id, "id_card.reinstate") == "Found again"
    assert _revoke(authz_client, card, "Lost again").status_code == 200
    assert _issue_new(authz_client, card, " New card please ").status_code == 200
    assert _audit_reason(session, card.id, "id_card.issue_new") == "New card please"


def test_bulk_revoke_audit_row_holds_the_reason(authz_client, session: Session) -> None:
    _, _, card, _ = _setup(authz_client, session, "RVZB")
    res = authz_client.post(
        f"{API}/bulk-transition",
        json={"card_ids": [card.id], "to_status": "REVOKED", "reason": "Cleared out"},
    )
    assert res.status_code == 200, res.text
    assert _audit_reason(session, card.id, "id_card.revoke") == "Cleared out"


def test_blocked_reasons_match_the_route_refusals(authz_client, session: Session) -> None:
    centre, sevadar, card, credential = _setup(authz_client, session, "RVM")
    assert _revoke(authz_client, card).status_code == 200
    ok = authz_client.get(f"{API}/{card.id}").json()
    assert (ok["reinstate_blocked_reason"], ok["issue_new_blocked_reason"]) == (None, None)

    sevadar.status = SevadarStatus.ON_BREAK
    session.add(sevadar)
    session.commit()
    _assert_blocked_matches_route(authz_client, card)
    sevadar.status = SevadarStatus.ACTIVE
    session.add(sevadar)
    session.commit()

    code = _revoked_code(session, credential, "compromised")
    detail = authz_client.get(f"{API}/{card.id}").json()
    res = _reinstate(authz_client, card)
    assert detail["reinstate_blocked_reason"] == res.json()["detail"]
    assert detail["issue_new_blocked_reason"] is None
    code.revocation_reason = "card_retired"  # type: ignore[assignment]
    session.add(code)
    session.commit()

    for event in _events(session, card.id, IdCardEventType.REVOKED):
        event.from_status = None
        session.add(event)
    session.commit()
    detail = authz_client.get(f"{API}/{card.id}").json()
    assert detail["reinstate_blocked_reason"] == _reinstate(authz_client, card).json()["detail"]
    assert detail["issue_new_blocked_reason"] is None

    assert _issue_new(authz_client, card).status_code == 200
    # The old row now has a newer card, so it shows no buttons at all.
    old = authz_client.get(f"{API}/{card.id}").json()
    assert (old["reinstate_blocked_reason"], old["issue_new_blocked_reason"]) == (None, None)
    assert (old["can_reinstate"], old["can_issue_new"]) == (False, False)


def test_live_card_blocks_both_buttons_with_the_route_text(authz_client, session: Session) -> None:
    _, sevadar, card, _ = _setup(authz_client, session, "RVJ")
    assert _revoke(authz_client, card).status_code == 200
    session.add(
        IdCard(
            centre_id=card.centre_id,
            sevadar_id=sevadar.id,
            status=IdCardStatus.DRAFT,
            issued_at=card.issued_at,
            active_key=sevadar.id,
        )
    )
    session.commit()

    _assert_blocked_matches_route(authz_client, card)


def test_returned_row_blocks_reinstate_with_issue_new_advice(
    authz_client, session: Session
) -> None:
    _, sevadar, card, _ = _setup(authz_client, session, "RVE")
    card.status = IdCardStatus.RETURNED
    card.active_key = None
    session.add(card)
    session.commit()

    detail = authz_client.get(f"{API}/{card.id}").json()
    res = _reinstate(authz_client, card)

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == (
        f"Reinstate card cannot be completed because Card Holder's card (card {sevadar.card_id}) "
        "is Returned, and only a revoked card can be reinstated. Open Card Holder's profile "
        "and choose Issue new card instead."
    )
    assert detail["reinstate_blocked_reason"] == res.json()["detail"]
    assert (detail["can_reinstate"], detail["can_issue_new"]) == (False, True)
    assert detail["issue_new_blocked_reason"] is None


def test_live_row_has_no_button_reasons(authz_client, session: Session) -> None:
    _, _, card, _ = _setup(authz_client, session, "RVK2")

    detail = authz_client.get(f"{API}/{card.id}").json()

    assert detail["reinstate_blocked_reason"] is None
    assert detail["issue_new_blocked_reason"] is None


def _reset_then_undo(authz_client, sevadar: Sevadar) -> None:
    base = f"/api/v1/sevadars/{sevadar.id}/qr-code"
    reset = authz_client.post(f"{base}/regenerate", json={"reason_code": "CARD_LOST"})
    assert reset.status_code == 200, reset.text
    undo = authz_client.post(f"{base}/revert", json={"confirm_cancel_printed": False})
    assert undo.status_code == 200, undo.text


def _active_codes(session: Session, sevadar_id: str) -> list[QrCredential]:
    session.expire_all()
    return list(
        session.exec(
            select(QrCredential).where(
                QrCredential.sevadar_id == sevadar_id,
                QrCredential.status == QrCredentialStatus.ACTIVE,
            )
        ).all()
    )


def test_cancelled_row_is_not_the_current_card_after_undo_and_revoke(
    authz_client, session: Session
) -> None:
    _, sevadar, card, _ = _setup(authz_client, session, "RVCX")
    _reset_then_undo(authz_client, sevadar)
    assert _revoke(authz_client, card).status_code == 200
    expected = (
        "Reset QR code cannot be completed because Card Holder's card "
        f"(card {sevadar.card_id}) is Revoked. Open Card Holder's profile and choose "
        "Reinstate card or Issue new card instead."
    )
    history = authz_client.get(f"{API}/history", params={"sevadar_id": sevadar.id})
    assert history.json()["reset_qr_blocked_reason"] == expected

    reset = authz_client.post(
        f"/api/v1/sevadars/{sevadar.id}/qr-code/regenerate", json={"reason_code": "CARD_LOST"}
    )

    assert reset.status_code == 409, reset.text
    assert reset.json()["detail"] == expected
    assert _active_codes(session, sevadar.id) == []
    rows = session.exec(select(IdCard).where(IdCard.sevadar_id == sevadar.id)).all()
    assert sorted(row.status for row in rows) == [IdCardStatus.CANCELLED, IdCardStatus.REVOKED]
    assert _reinstate(authz_client, card).status_code == 200


def test_reset_refused_when_the_sevadar_has_rows_but_no_current_card(
    authz_client, session: Session
) -> None:
    _, sevadar, card, credential = _setup(authz_client, session, "RVNL")
    card.status = IdCardStatus.LOST
    card.active_key = None
    session.add(card)
    credential.status = QrCredentialStatus.REVOKED
    credential.active_key = None
    session.add(credential)
    session.commit()

    reset = authz_client.post(
        f"/api/v1/sevadars/{sevadar.id}/qr-code/regenerate", json={"reason_code": "CARD_LOST"}
    )

    assert reset.status_code == 409, reset.text
    assert reset.json()["detail"] == (
        "Reset QR code cannot be completed because Card Holder has no current card "
        f"(card {sevadar.card_id}). Ask the system administrator to check Card Holder's "
        "card, then try again."
    )
    assert _active_codes(session, sevadar.id) == []


def test_print_names_the_revoked_card_not_the_cancelled_one(authz_client, session: Session) -> None:
    centre = _print_centre(session, "RVPC")
    user = _register_user(session, "revoke-print-cancelled")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    sevadar = _make_sevadar_with_photo(session, centre.id, "Undone")
    card = session.exec(select(IdCard).where(IdCard.sevadar_id == sevadar.id)).one()
    card.qr_credential_id = issue_qr_credential(
        session, sevadar_id=sevadar.id, centre_id=centre.id, actor_id=user.id
    ).credential.id
    session.add(card)
    session.commit()
    _reset_then_undo(authz_client, sevadar)
    assert _revoke(authz_client, card).status_code == 200

    res = authz_client.post(
        f"{API}/paper-print", json={"centre_id": centre.id, "sevadar_ids": [sevadar.id]}
    )

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == (
        "Print as PDF cannot be completed because Undone Print's card "
        f"(card {sevadar.card_id}) is Revoked. Open Undone Print's profile and choose "
        "Reinstate card or Issue new card, then try again."
    )


def test_old_returned_row_cannot_be_revoked_after_issue_new(authz_client, session: Session) -> None:
    _, sevadar, card, _ = _setup(authz_client, session, "RVRR")
    card.status = IdCardStatus.RETURNED
    card.active_key = None
    session.add(card)
    session.commit()
    new_id = _issue_new(authz_client, card).json()["id"]

    res = _revoke(authz_client, card)

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == (
        f"Revoke card cannot be completed because Card Holder's card (card {sevadar.card_id}) "
        "is Returned, so it cannot be changed to Revoked. Open Card Holder's profile to see "
        "the current card, then try again."
    )
    new = _fresh(session, IdCard, new_id)
    assert new.active_key == sevadar.id
    assert _fresh(session, QrCredential, new.qr_credential_id or "").status == (
        QrCredentialStatus.ACTIVE
    )
    assert _fresh(session, IdCard, card.id).status == IdCardStatus.RETURNED
