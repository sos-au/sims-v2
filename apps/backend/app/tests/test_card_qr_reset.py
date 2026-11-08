"""QR reset with a reason, and undo."""

from __future__ import annotations

import pytest
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.id_card import IdCard, IdCardEvent, IdCardEventType, IdCardStatus
from app.models.qr_credential import (
    QrCredential,
    QrCredentialKind,
    QrCredentialRevocationReason,
    QrCredentialStatus,
)
from app.models.sevadar import Sevadar
from app.models.user import User
from app.services.qr_credentials import issue_qr_credential
from app.tests.card_helpers import make_sevadar_with_card
from app.tests.test_id_cards_register import _make_centre as _register_centre
from app.tests.test_qr_credentials import _make_centre, _make_user

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _base(sevadar: Sevadar) -> str:
    return f"/api/v1/sevadars/{sevadar.id}/qr-code"


def _setup(
    authz_client, session: Session, code: str, *, legacy: bool = False
) -> tuple[Centre, Sevadar, IdCard, QrCredential]:
    centre = _register_centre(session, code)
    user = _make_user(session, f"reset-{code.lower()}", centre.id)
    sevadar, card = make_sevadar_with_card(session, centre, simsv1_sevadar_id=None)
    if legacy:
        credential = QrCredential(
            sevadar_id=sevadar.id,
            centre_id=centre.id,
            id_qr_code=f"legacy-{code}",
            kind=QrCredentialKind.LEGACY,
            status=QrCredentialStatus.ACTIVE,
            issued_at=card.issued_at,
        )
        session.add(credential)
        session.flush()
    else:
        credential = issue_qr_credential(
            session, sevadar_id=sevadar.id, centre_id=centre.id, actor_id=user.id
        ).credential
    card.qr_credential_id = credential.id
    session.add(card)
    session.commit()
    authz_client.set_user(user)
    return centre, sevadar, card, credential


def _reset(authz_client, sevadar: Sevadar, code: str = "CARD_LOST", reason: str | None = None):
    body: dict[str, str] = {"reason_code": code}
    if reason is not None:
        body["reason"] = reason
    return authz_client.post(f"{_base(sevadar)}/regenerate", json=body)


def _undo(authz_client, sevadar: Sevadar, confirm: bool = False):
    return authz_client.post(f"{_base(sevadar)}/revert", json={"confirm_cancel_printed": confirm})


def _rows(session: Session, sevadar: Sevadar) -> list[IdCard]:
    session.expire_all()
    return list(
        session.exec(
            select(IdCard).where(IdCard.sevadar_id == sevadar.id).order_by(IdCard.issued_at)
        ).all()
    )


def _credential(session: Session, credential_id: str) -> QrCredential:
    session.expire_all()
    found = session.get(QrCredential, credential_id)
    assert found is not None
    return found


def test_reset_closes_row_with_reason_and_starts_new_row(authz_client, session: Session) -> None:
    _, sevadar, old, _ = _setup(authz_client, session, "QR1")

    res = _reset(authz_client, sevadar)

    assert res.status_code == 200, res.text
    rows = _rows(session, sevadar)
    assert len(rows) == 2
    closed = session.get(IdCard, old.id)
    new = next(row for row in rows if row.id != old.id)
    assert closed is not None
    assert closed.status == IdCardStatus.LOST and closed.active_key is None
    assert new.status == IdCardStatus.DRAFT and new.replaces_id == old.id
    assert new.active_key == sevadar.id and closed.replaced_by_id == new.id
    assert new.qr_credential_id == res.json()["qr_credential_id"]
    for card in (closed, new):
        events = session.exec(
            select(IdCardEvent).where(
                IdCardEvent.id_card_id == card.id,
                IdCardEvent.event_type == IdCardEventType.QR_RESET,
            )
        ).all()
        assert len(events) == 1 and events[0].qr_credential_id == new.qr_credential_id
    close_event = session.exec(
        select(IdCardEvent).where(
            IdCardEvent.id_card_id == old.id, IdCardEvent.event_type == IdCardEventType.QR_RESET
        )
    ).one()
    assert close_event.reason_code == "CARD_LOST" and close_event.from_status == "DRAFT"


@pytest.mark.parametrize(
    ("code", "closing"),
    [
        ("CARD_DAMAGED_RETURNED", IdCardStatus.DAMAGED_RETURNED),
        ("OTHER", IdCardStatus.REPLACED),
    ],
)
def test_reset_reason_picks_closing_status(
    authz_client, session: Session, code: str, closing: IdCardStatus
) -> None:
    _, sevadar, old, _ = _setup(authz_client, session, f"QS{len(code)}")

    res = _reset(authz_client, sevadar, code, "Torn in the wash")

    assert res.status_code == 200, res.text
    session.expire_all()
    assert session.get(IdCard, old.id).status == closing  # type: ignore[union-attr]


def test_reset_other_needs_text(authz_client, session: Session) -> None:
    _, sevadar, _, _ = _setup(authz_client, session, "QR2")

    for reason in (None, "   "):
        res = _reset(authz_client, sevadar, "OTHER", reason)
        assert res.status_code == 422, res.text
        assert res.json()["detail"] == (
            "Reset QR code cannot be completed because the reason is Other but no reason "
            "was typed. Type the reason, then try again."
        )
    assert len(_rows(session, sevadar)) == 1


def test_reset_of_v1_code_marks_it_replaced(authz_client, session: Session) -> None:
    _, sevadar, _, legacy = _setup(authz_client, session, "QR3", legacy=True)

    res = _reset(authz_client, sevadar)

    assert res.status_code == 200, res.text
    old = _credential(session, legacy.id)
    assert old.status == QrCredentialStatus.REPLACED
    assert old.revocation_reason == QrCredentialRevocationReason.REPLACED


@pytest.mark.parametrize("closed", [IdCardStatus.REVOKED, IdCardStatus.RETURNED])
def test_reset_refused_while_card_revoked(
    authz_client, session: Session, closed: IdCardStatus
) -> None:
    _, sevadar, card, _ = _setup(authz_client, session, f"QR4{closed.value[:2]}")
    card.status = closed
    card.active_key = None
    session.add(card)
    session.commit()
    label = "Revoked" if closed == IdCardStatus.REVOKED else "Returned"

    res = _reset(authz_client, sevadar)

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == (
        f"Reset QR code cannot be completed because Card Holder's card (card {sevadar.card_id}) "
        f"is {label}. Open Card Holder's profile and choose Reinstate card or Issue new card "
        "instead."
    )
    assert len(_rows(session, sevadar)) == 1


def test_undo_restores_old_code_and_row(authz_client, session: Session) -> None:
    _, sevadar, old, old_cred = _setup(authz_client, session, "QR5")
    old.status = IdCardStatus.PRINTED
    session.add(old)
    session.commit()
    _reset(authz_client, sevadar)

    res = _undo(authz_client, sevadar)

    assert res.status_code == 200, res.text
    session.expire_all()
    reopened = session.get(IdCard, old.id)
    assert reopened is not None
    assert reopened.status == IdCardStatus.PRINTED and reopened.active_key == sevadar.id
    assert reopened.replaced_by_id is None
    assert _credential(session, old_cred.id).status == QrCredentialStatus.ACTIVE
    cancelled = next(row for row in _rows(session, sevadar) if row.id != old.id)
    assert cancelled.status == IdCardStatus.CANCELLED and cancelled.active_key is None
    assert _credential(session, cancelled.qr_credential_id or "").status != (
        QrCredentialStatus.ACTIVE
    )
    for card in (reopened, cancelled):
        assert (
            session.exec(
                select(IdCardEvent).where(
                    IdCardEvent.id_card_id == card.id,
                    IdCardEvent.event_type == IdCardEventType.QR_RESET_UNDONE,
                )
            ).first()
            is not None
        )


@pytest.mark.parametrize(
    ("newer", "phrase"),
    [(IdCardStatus.PRINTED, "was already printed"), (IdCardStatus.ACTIVE, "was already given to")],
)
def test_undo_of_printed_new_card_needs_confirmation(
    authz_client, session: Session, newer: IdCardStatus, phrase: str
) -> None:
    _, sevadar, old, _ = _setup(authz_client, session, f"QR6{newer.value[:2]}")
    _reset(authz_client, sevadar)
    new = next(row for row in _rows(session, sevadar) if row.id != old.id)
    new.status = newer
    session.add(new)
    session.commit()

    res = _undo(authz_client, sevadar)

    assert res.status_code == 409, res.text
    detail = res.json()["detail"]
    assert detail.startswith("Undo QR reset cannot be completed because Card Holder's new card")
    assert phrase in detail
    assert detail.endswith("Confirm that the new card can stop working, then try again.")
    assert session.get(IdCard, new.id).status == newer  # type: ignore[union-attr]

    assert _undo(authz_client, sevadar, confirm=True).status_code == 200


def test_undo_brings_back_v1_code(authz_client, session: Session) -> None:
    _, sevadar, _, legacy = _setup(authz_client, session, "QR7", legacy=True)
    _reset(authz_client, sevadar)

    res = _undo(authz_client, sevadar)

    assert res.status_code == 200, res.text
    restored = _credential(session, legacy.id)
    assert restored.status == QrCredentialStatus.ACTIVE
    assert restored.kind == QrCredentialKind.LEGACY


def test_second_undo_is_refused(authz_client, session: Session) -> None:
    _, sevadar, _, _ = _setup(authz_client, session, "QR8")
    _reset(authz_client, sevadar)
    assert _undo(authz_client, sevadar).status_code == 200

    res = _undo(authz_client, sevadar)

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == (
        "Undo QR reset cannot be completed because Card Holder's QR code has not been reset "
        "since it was last changed, so there is nothing to undo."
    )


def test_second_undo_does_not_undo_an_earlier_reset(authz_client, session: Session) -> None:
    _, sevadar, _, _ = _setup(authz_client, session, "QR9")
    _reset(authz_client, sevadar)
    _reset(authz_client, sevadar, "CARD_DAMAGED_RETURNED")
    assert _undo(authz_client, sevadar).status_code == 200

    assert _undo(authz_client, sevadar).status_code == 409


def test_reset_after_undo_makes_brand_new_code(authz_client, session: Session) -> None:
    _, sevadar, old, old_cred = _setup(authz_client, session, "QRA")
    first = _reset(authz_client, sevadar).json()["qr_credential_id"]
    _undo(authz_client, sevadar)

    again = _reset(authz_client, sevadar, "CARD_DAMAGED_RETURNED")

    assert again.status_code == 200, again.text
    assert "qr_code" not in again.json()
    assert again.json()["qr_credential_id"] not in (first, old_cred.id, None)
    rows = _rows(session, sevadar)
    assert len(rows) == 3
    live = [row for row in rows if row.active_key is not None]
    assert len(live) == 1 and live[0].status == IdCardStatus.DRAFT
    session.expire_all()
    restored = session.get(IdCard, old.id)
    assert restored is not None
    assert restored.status == IdCardStatus.DAMAGED_RETURNED
    assert restored.replaced_by_id == live[0].id and live[0].replaces_id == old.id
    assert live[0].qr_credential_id == again.json()["qr_credential_id"]
    for card in (restored, live[0]):
        events = session.exec(
            select(IdCardEvent).where(
                IdCardEvent.id_card_id == card.id,
                IdCardEvent.event_type == IdCardEventType.QR_RESET,
            )
        ).all()
        assert events and events[-1].qr_credential_id == live[0].qr_credential_id

    assert _undo(authz_client, sevadar).status_code == 200
    session.expire_all()
    assert session.get(IdCard, old.id).active_key == sevadar.id  # type: ignore[union-attr]
    assert _credential(session, old_cred.id).status == QrCredentialStatus.ACTIVE


def test_undo_refused_when_a_later_code_sits_between(authz_client, session: Session) -> None:
    centre, sevadar, _, _ = _setup(authz_client, session, "QRM")
    _reset(authz_client, sevadar)
    actor = session.exec(select(User).where(User.username == "reset-qrm")).one()
    issue_qr_credential(session, sevadar_id=sevadar.id, centre_id=centre.id, actor_id=actor.id)
    session.commit()

    res = _undo(authz_client, sevadar)

    assert res.status_code == 409, res.text
    assert "nothing to undo" in res.json()["detail"]


def test_undo_without_live_row_but_with_closed_rows_is_refused(
    authz_client, session: Session
) -> None:
    _, sevadar, card, _ = _setup(authz_client, session, "QRL")
    card.status = IdCardStatus.REVOKED
    card.active_key = None
    session.add(card)
    session.commit()

    res = _undo(authz_client, sevadar)

    assert res.status_code == 409, res.text
    assert "nothing to undo" in res.json()["detail"]


def test_reset_without_card_changes_only_the_code(authz_client, session: Session) -> None:
    from app.tests.test_qr_credentials import _make_sevadar

    centre = _make_centre(session, "QRB")
    sevadar = _make_sevadar(session, centre.id)
    user = _make_user(session, "reset-qrb", centre.id)
    issue_qr_credential(session, sevadar_id=sevadar.id, centre_id=centre.id, actor_id=user.id)
    session.commit()
    authz_client.set_user(user)

    assert _reset(authz_client, sevadar).status_code == 200
    assert _rows(session, sevadar) == []
    assert _undo(authz_client, sevadar).status_code == 200


@pytest.mark.parametrize(
    ("code", "typed", "expected"),
    [
        ("OTHER", "  Chewed by the dog  ", "Chewed by the dog"),
        ("CARD_LOST", None, "Lost"),
        ("CARD_DAMAGED_RETURNED", None, "Card damaged and returned"),
    ],
)
def test_reset_audit_row_holds_the_reason(
    authz_client, session: Session, code: str, typed: str | None, expected: str
) -> None:
    _, sevadar, old, _ = _setup(authz_client, session, f"QA{code[:3]}")

    assert _reset(authz_client, sevadar, code, typed).status_code == 200

    row = session.exec(
        select(AuditLog).where(AuditLog.entity_id == old.id, AuditLog.action == "id_card.qr_reset")
    ).one()
    assert row.reason == expected
