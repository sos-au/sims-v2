"""Card comments: one card or many, any status, with history and audit."""

from __future__ import annotations

import pytest
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.id_card import IdCard, IdCardEvent, IdCardEventType, IdCardStatus
from app.models.sevadar import Sevadar
from app.tests.card_helpers import make_sevadar_with_card
from app.tests.test_card_permissions import _user_with_codes
from app.tests.test_id_cards_register import _assign, _make_centre, _make_user

API = "/api/v1/id-cards"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _cards(
    authz_client, session: Session, code: str, count: int = 1
) -> tuple[Centre, list[IdCard]]:
    centre = _make_centre(session, code)
    user = _make_user(session, f"comment-{code.lower()}")
    _assign(session, user, centre.id)
    authz_client.set_user(user)
    cards = [
        make_sevadar_with_card(
            session, centre, first_name=f"Sev{n}", last_name="Holder", simsv1_sevadar_id=None
        )[1]
        for n in range(count)
    ]
    return centre, cards


def _second_centre(session: Session, code: str) -> Centre:
    centre = Centre(name=f"Centre {code}", code=code, state="VIC")
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _comment_events(session: Session, card_id: str) -> list[IdCardEvent]:
    session.expire_all()
    return list(
        session.exec(
            select(IdCardEvent).where(
                IdCardEvent.id_card_id == card_id,
                IdCardEvent.event_type == IdCardEventType.COMMENT,
            )
        ).all()
    )


def test_single_comment_sets_column_and_event(authz_client, session: Session) -> None:
    _, [card] = _cards(authz_client, session, "CM1")

    res = authz_client.post(f"{API}/{card.id}/comments", json={"comment": "  Photo is old  "})

    assert res.status_code == 200, res.text
    assert res.json()["comments"] == "Photo is old"
    events = _comment_events(session, card.id)
    assert [e.reason for e in events] == ["Photo is old"]
    session.refresh(card)
    assert card.comments == "Photo is old"
    assert card.updated_by is not None


def test_latest_comment_replaces_column(authz_client, session: Session) -> None:
    _, [card] = _cards(authz_client, session, "CM2")
    authz_client.post(f"{API}/{card.id}/comments", json={"comment": "First"})
    res = authz_client.post(f"{API}/{card.id}/comments", json={"comment": "Second"})

    assert res.json()["comments"] == "Second"
    assert [e.reason for e in _comment_events(session, card.id)] == ["First", "Second"]


def test_closed_card_takes_a_comment(authz_client, session: Session) -> None:
    _, [card] = _cards(authz_client, session, "CM3")
    card.status = IdCardStatus.CANCELLED
    card.active_key = None
    session.add(card)
    session.commit()

    res = authz_client.post(f"{API}/{card.id}/comments", json={"comment": "Kept for records"})

    assert res.status_code == 200, res.text


@pytest.mark.parametrize("comment", ["", "   ", "x" * 2001])
def test_comment_length_is_checked(authz_client, session: Session, comment: str) -> None:
    _, [card] = _cards(authz_client, session, "CM4")
    res = authz_client.post(f"{API}/{card.id}/comments", json={"comment": comment})
    assert res.status_code == 422


def test_bulk_comment_writes_each_card(authz_client, session: Session) -> None:
    _, cards = _cards(authz_client, session, "CM5", count=3)

    res = authz_client.post(
        f"{API}/comments", json={"card_ids": [c.id for c in cards], "comment": "Batch note"}
    )

    assert res.status_code == 200, res.text
    assert [i["comments"] for i in res.json()["items"]] == ["Batch note"] * 3
    for card in cards:
        assert [e.reason for e in _comment_events(session, card.id)] == ["Batch note"]
    session.expire_all()
    rows = session.exec(select(AuditLog).where(AuditLog.action == "id_card.comment")).all()
    assert {r.entity_id for r in rows} == {c.id for c in cards}


def test_bulk_missing_card_changes_nothing(authz_client, session: Session) -> None:
    _, [card] = _cards(authz_client, session, "CM6")

    res = authz_client.post(
        f"{API}/comments", json={"card_ids": [card.id, "missing-id"], "comment": "Note"}
    )

    assert res.status_code == 404
    assert res.json()["detail"] == (
        "Add comment cannot be completed because one of the selected cards no longer exists. "
        "Refresh the page, then try again. No cards were changed."
    )
    assert _comment_events(session, card.id) == []


def test_single_missing_card_message(authz_client, session: Session) -> None:
    _cards(authz_client, session, "CM7")
    res = authz_client.post(f"{API}/missing-id/comments", json={"comment": "Note"})
    assert res.status_code == 404
    assert res.json()["detail"] == (
        "Add comment cannot be completed because this ID card no longer exists. "
        "Refresh the page, then try again."
    )


def test_single_out_of_scope_names_centre_and_sevadar(authz_client, session: Session) -> None:
    _, [mine] = _cards(authz_client, session, "CM8")
    other = _second_centre(session, "CM9")
    sevadar, theirs = make_sevadar_with_card(
        session, other, first_name="Far", last_name="Away", simsv1_sevadar_id=None
    )

    res = authz_client.post(f"{API}/{theirs.id}/comments", json={"comment": "Note"})

    assert res.status_code == 403
    assert res.json()["detail"] == (
        f"Add comment cannot be completed because your role does not allow adding comments "
        f"to Far Away's card (card {sevadar.card_id}) at Centre CM9. "
        "Ask your administrator for access to Centre CM9, then try again."
    )
    assert _comment_events(session, theirs.id) == []
    assert _comment_events(session, mine.id) == []


def test_bulk_out_of_scope_lists_cards_and_writes_nothing(authz_client, session: Session) -> None:
    _, [mine] = _cards(authz_client, session, "CMA")
    other = _second_centre(session, "CMB")
    sevadar, theirs = make_sevadar_with_card(
        session, other, first_name="Far", last_name="Away", simsv1_sevadar_id=None
    )

    res = authz_client.post(
        f"{API}/comments", json={"card_ids": [mine.id, theirs.id], "comment": "Note"}
    )

    assert res.status_code == 403
    detail = res.json()["detail"]
    assert detail.startswith("Add comment cannot be completed for 1 of the 2 selected cards. ")
    assert (
        f"Far Away (card {sevadar.card_id}): your role does not allow comments at Centre CMB."
        in detail
    )
    assert "No cards were changed." in detail
    assert _comment_events(session, mine.id) == []


def test_comment_needs_write_permission(authz_client, session: Session) -> None:
    user, centre = _user_with_codes(session, "reader", {"id_cards.read"})
    authz_client.set_user(user)
    _, card = make_sevadar_with_card(session, centre, simsv1_sevadar_id=None)

    one = authz_client.post(f"{API}/{card.id}/comments", json={"comment": "Note"})
    many = authz_client.post(f"{API}/comments", json={"card_ids": [card.id], "comment": "Note"})

    assert one.status_code == 403
    assert many.status_code == 403


def test_history_shows_comment_with_actor(authz_client, session: Session) -> None:
    _, [card] = _cards(authz_client, session, "CMC")
    authz_client.post(f"{API}/{card.id}/comments", json={"comment": "Check the spelling"})
    sevadar = session.get(Sevadar, card.sevadar_id)
    assert sevadar is not None

    res = authz_client.get(f"{API}/history", params={"sevadar_id": sevadar.id})

    items = [i for i in res.json()["items"] if i["event_type"] == "COMMENT"]
    assert [i["reason"] for i in items] == ["Check the spelling"]
    assert items[0]["actor_name"]


def test_audit_row_records_old_and_new(authz_client, session: Session) -> None:
    _, [card] = _cards(authz_client, session, "CMD")
    authz_client.post(f"{API}/{card.id}/comments", json={"comment": "One"})
    authz_client.post(f"{API}/{card.id}/comments", json={"comment": "Two"})

    session.expire_all()
    rows = session.exec(
        select(AuditLog).where(AuditLog.action == "id_card.comment").order_by(AuditLog.created_at)
    ).all()
    assert [(r.field, r.new_value) for r in rows] == [("comments", "One"), ("comments", "Two")]
    assert rows[1].old_value == "One"


def test_full_length_comment_is_stored_and_read_back(authz_client, session: Session) -> None:
    _, cards = _cards(authz_client, session, "CME", count=2)
    text = "a" * 2000

    one = authz_client.post(f"{API}/{cards[0].id}/comments", json={"comment": text})
    many = authz_client.post(
        f"{API}/comments", json={"card_ids": [c.id for c in cards], "comment": text[:-1] + "b"}
    )

    assert one.status_code == 200, one.text
    assert one.json()["comments"] == text
    assert [e.reason for e in _comment_events(session, cards[0].id)][0] == text
    assert many.status_code == 200, many.text
    assert [i["comments"] for i in many.json()["items"]] == [text[:-1] + "b"] * 2
    assert [e.reason for e in _comment_events(session, cards[1].id)] == [text[:-1] + "b"]
    history = authz_client.get(f"{API}/history", params={"sevadar_id": cards[1].sevadar_id})
    reasons = [i["reason"] for i in history.json()["items"] if i["event_type"] == "COMMENT"]
    assert reasons == [text[:-1] + "b"]
