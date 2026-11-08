"""Card history for one sevadar: counts, order, names, bounds and the blocked-reason flags."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlmodel import Session, select

from app.core.time import utc_now
from app.models.id_card import (
    IdCard,
    IdCardEvent,
    IdCardEventSource,
    IdCardEventType,
    IdCardStatus,
)
from app.models.sevadar import Sevadar
from app.models.user import User
from app.services.id_cards import _append_event
from app.tests.test_card_qr_reset import _reset, _setup, _undo
from app.tests.test_qr_credentials import _make_centre, _make_user

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]

URL = "/api/v1/id-cards/history"


def _history(authz_client, sevadar: Sevadar):
    return authz_client.get(URL, params={"sevadar_id": sevadar.id})


def _event(
    session: Session,
    card: IdCard,
    event_type: IdCardEventType,
    *,
    at: datetime,
    actor_id: str | None = None,
    source: IdCardEventSource = IdCardEventSource.API,
    reason: str | None = None,
) -> IdCardEvent:
    event = _append_event(
        session,
        card=card,
        event_type=event_type,
        actor_id=actor_id,
        source=source,
        reason=reason,
    )
    event.occurred_at = at
    session.add(event)
    session.commit()
    return event


def test_history_counts_and_order(authz_client, session: Session) -> None:
    _, sevadar, card, _ = _setup(authz_client, session, "H1")
    base = utc_now() - timedelta(days=10)
    plan = [
        (IdCardEventType.MARKED_PRINTED, 1),
        (IdCardEventType.REPRINTED, 2),
        (IdCardEventType.REPRINTED, 3),
        (IdCardEventType.REVOKED, 4),
        (IdCardEventType.REINSTATED, 5),
    ]
    for event_type, day in plan:
        _event(session, card, event_type, at=base + timedelta(days=day))
    assert _reset(authz_client, sevadar).status_code == 200

    res = _history(authz_client, sevadar)

    assert res.status_code == 200, res.text
    body = res.json()
    assert body["counts"] == {
        "printed": 1,
        "reprinted": 2,
        "qr_reset": 1,
        "revoked": 1,
        "reinstated": 1,
        "new_card_issued": 0,
    }
    times = [item["occurred_at"] for item in body["items"]]
    assert times == sorted(times, reverse=True)
    resets = [item for item in body["items"] if item["event_type"] == "QR_RESET"]
    assert len(resets) == 1 and resets[0]["card_status"] == "LOST"
    assert resets[0]["reason_code"] == "CARD_LOST"


def test_history_names_actor(authz_client, session: Session) -> None:
    _, sevadar, card, _ = _setup(authz_client, session, "H2")
    actor = User(username="printer-h2", email="h2@sims.org.au", first_name="Asha", last_name="Rai")
    session.add(actor)
    session.commit()
    _event(session, card, IdCardEventType.MARKED_PRINTED, at=utc_now(), actor_id=actor.id)
    _event(session, card, IdCardEventType.COMMENT, at=utc_now(), actor_id="not-a-user")

    items = _history(authz_client, sevadar).json()["items"]

    names = {item["event_type"]: item["actor_name"] for item in items}
    assert names["MARKED_PRINTED"] == "Asha Rai"
    assert names["COMMENT"] is None


def test_history_v1_print_counts_as_print_without_reason(authz_client, session: Session) -> None:
    _, sevadar, card, _ = _setup(authz_client, session, "H3")
    _event(
        session,
        card,
        IdCardEventType.MARKED_PRINTED,
        at=utc_now() - timedelta(days=400),
        source=IdCardEventSource.MIGRATION,
        reason="SIMS v1 card 123 issued 2024-01-01",
    )

    body = _history(authz_client, sevadar).json()

    item = next(i for i in body["items"] if i["event_type"] == "MARKED_PRINTED")
    assert item["reason"] is None and item["reason_code"] is None
    assert body["counts"]["printed"] == 1 and body["counts"]["reprinted"] == 0


def test_history_with_only_v1_prints_counts_first_as_printed(
    authz_client, session: Session
) -> None:
    _, sevadar, card, _ = _setup(authz_client, session, "H4")
    for day in (400, 300, 200):
        _event(
            session,
            card,
            IdCardEventType.MARKED_PRINTED,
            at=utc_now() - timedelta(days=day),
            source=IdCardEventSource.MIGRATION,
        )

    counts = _history(authz_client, sevadar).json()["counts"]

    assert counts["printed"] == 1 and counts["reprinted"] == 2


def test_history_is_bounded_to_200(authz_client, session: Session) -> None:
    _, sevadar, card, _ = _setup(authz_client, session, "H5")
    base = utc_now() - timedelta(days=1)
    for minute in range(210):
        _append_event(
            session,
            card=card,
            event_type=IdCardEventType.REPRINTED,
            actor_id=None,
            source=IdCardEventSource.API,
        ).occurred_at = base + timedelta(minutes=minute)
    session.commit()

    body = _history(authz_client, sevadar).json()

    assert len(body["items"]) == 200
    assert body["counts"]["printed"] == 1 and body["counts"]["reprinted"] == 209
    times = [item["occurred_at"] for item in body["items"]]
    assert times == sorted(times, reverse=True)


def test_history_needs_read_at_sevadar_centre(authz_client, session: Session) -> None:
    centre, sevadar, _, _ = _setup(authz_client, session, "H6")
    other = _make_centre(session, "H6X")
    outsider = _make_user(session, "outsider-h6", other.id)
    authz_client.set_user(outsider)

    res = _history(authz_client, sevadar)

    assert res.status_code == 403
    assert res.json()["detail"] == (
        "Card history cannot be shown because your role does not allow you to see ID cards "
        f"at {centre.name}. Ask your administrator for access, then try again."
    )


def test_history_of_missing_sevadar_is_refused(authz_client, session: Session) -> None:
    _, sevadar, _, _ = _setup(authz_client, session, "H7")

    res = authz_client.get(URL, params={"sevadar_id": "no-such-sevadar"})

    assert res.status_code == 404
    assert res.json()["detail"] == (
        "Card history cannot be shown because this sevadar no longer exists. Refresh the page."
    )


def test_history_has_no_qr_code_values(authz_client, session: Session) -> None:
    from app.models.qr_credential import QrCredential

    _, sevadar, _, credential = _setup(authz_client, session, "H8")
    assert _reset(authz_client, sevadar).status_code == 200

    text = _history(authz_client, sevadar).text

    session.expire_all()
    codes = session.exec(select(QrCredential.id_qr_code)).all()
    assert credential.id_qr_code and codes
    assert all(code not in text for code in codes if code)
    assert "id_qr_code" not in text


def test_history_times_are_utc_and_time_zone_is_the_database_centre(
    authz_client, session: Session
) -> None:
    centre, sevadar, card, _ = _setup(authz_client, session, "H9")
    _event(session, card, IdCardEventType.MARKED_PRINTED, at=utc_now())

    body = _history(authz_client, sevadar).json()

    stamp = body["items"][0]["occurred_at"]
    assert stamp.endswith(("Z", "+00:00"))
    assert datetime.fromisoformat(stamp).utcoffset() == timedelta(0)
    assert body["time_zone"] == centre.timezone


def test_blocked_reasons_are_none_when_possible(authz_client, session: Session) -> None:
    _, sevadar, _, _ = _setup(authz_client, session, "HB1")

    body = _history(authz_client, sevadar).json()

    assert body["reset_qr_blocked_reason"] is None
    assert body["undo_qr_reset_blocked_reason"] == _undo(authz_client, sevadar).json()["detail"]
    assert _reset(authz_client, sevadar).status_code == 200
    after = _history(authz_client, sevadar).json()
    assert after["reset_qr_blocked_reason"] is None
    assert after["undo_qr_reset_blocked_reason"] is None


@pytest.mark.parametrize("closed", [IdCardStatus.REVOKED, IdCardStatus.RETURNED])
def test_blocked_reasons_match_routes_for_a_closed_card(
    authz_client, session: Session, closed: IdCardStatus
) -> None:
    _, sevadar, card, _ = _setup(authz_client, session, f"HB2{closed.value[:2]}")
    card.status = closed
    card.active_key = None
    session.add(card)
    session.commit()

    body = _history(authz_client, sevadar).json()

    reset = _reset(authz_client, sevadar)
    undo = _undo(authz_client, sevadar)
    assert reset.status_code == 409 and undo.status_code == 409
    assert body["reset_qr_blocked_reason"] == reset.json()["detail"]
    assert body["undo_qr_reset_blocked_reason"] == undo.json()["detail"]


def test_undo_flag_is_none_when_only_confirmation_is_missing(
    authz_client, session: Session
) -> None:
    _, sevadar, _, _ = _setup(authz_client, session, "HB3")
    assert _reset(authz_client, sevadar).status_code == 200
    new = session.exec(
        select(IdCard).where(IdCard.sevadar_id == sevadar.id, IdCard.status == IdCardStatus.DRAFT)
    ).one()
    new.status = IdCardStatus.PRINTED
    session.add(new)
    session.commit()

    body = _history(authz_client, sevadar).json()

    assert body["undo_qr_reset_blocked_reason"] is None
    assert _undo(authz_client, sevadar).status_code == 409


def test_blocked_reasons_match_routes_after_a_second_undo(authz_client, session: Session) -> None:
    _, sevadar, _, _ = _setup(authz_client, session, "HB4")
    assert _reset(authz_client, sevadar).status_code == 200
    assert _undo(authz_client, sevadar).status_code == 200

    body = _history(authz_client, sevadar).json()

    second = _undo(authz_client, sevadar)
    assert second.status_code == 409
    assert body["undo_qr_reset_blocked_reason"] == second.json()["detail"]
