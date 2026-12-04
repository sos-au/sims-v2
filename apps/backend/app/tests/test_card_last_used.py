"""Card history extras: when the current card was last used, and the printed card text."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from sqlmodel import Session, col, select

import app.api.routes.qr_credentials as qr_routes
from app.core.time import utc_now
from app.models.attendance import SevadarAttendance
from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.id_card import IdCard
from app.models.sangat import Sangat, SangatStatus
from app.models.sevadar import Sevadar, SevadarStatus
from app.services.id_card_paper_print import card_return_address, get_approved_template
from app.services.qr_credentials import issue_qr_credential
from app.tests.card_helpers import make_sevadar_with_card
from app.tests.test_card_qr_reset import _reset
from app.tests.test_id_cards_register import _make_centre as _register_centre
from app.tests.test_qr_credentials import _make_user

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]

API = "/api/v1"


def _setup(authz_client, session: Session, code: str) -> tuple[str, Sevadar, str]:
    centre = _register_centre(session, code)
    user = _make_user(session, f"used-{code.lower()}", centre.id)
    sevadar, card = make_sevadar_with_card(session, centre, simsv1_sevadar_id=None)
    issued = issue_qr_credential(
        session, sevadar_id=sevadar.id, centre_id=centre.id, actor_id=user.id
    )
    card.qr_credential_id = issued.credential.id
    session.add(card)
    session.commit()
    authz_client.set_user(user)
    return centre.id, sevadar, issued.token


def _scan(authz_client, route: str, centre_id: str, token: str):
    return authz_client.post(
        f"{API}/qr-credentials/{route}", json={"token": token, "centre_id": centre_id}
    )


def _last_used(authz_client, sevadar: Sevadar) -> datetime | None:
    res = authz_client.get(f"{API}/id-cards/history", params={"sevadar_id": sevadar.id})
    assert res.status_code == 200, res.text
    value = res.json()["last_used_at"]
    if value is None:
        return None
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _move_check_in(session: Session, sevadar: Sevadar, days_ago: int) -> datetime:
    """Put the check-in in the past so a later scan would show if it were counted."""
    row = session.exec(
        select(SevadarAttendance).where(SevadarAttendance.sevadar_id == sevadar.id)
    ).one()
    moved = (utc_now() - timedelta(days=days_ago)).replace(microsecond=0)
    row.event_time = moved
    session.add(row)
    session.commit()
    return _aware(moved)


def test_never_used_card_has_no_last_used(authz_client, session: Session) -> None:
    _, sevadar, _ = _setup(authz_client, session, "LU1")

    assert _last_used(authz_client, sevadar) is None


def test_accepted_check_in_sets_last_used(authz_client, session: Session) -> None:
    centre_id, sevadar, token = _setup(authz_client, session, "LU2")
    assert _scan(authz_client, "check-in", centre_id, token).status_code == 201

    checked_in = _move_check_in(session, sevadar, days_ago=2)

    assert _last_used(authz_client, sevadar) == checked_in


def test_accepted_check_out_counts_as_use(authz_client, session: Session) -> None:
    centre_id, sevadar, token = _setup(authz_client, session, "LU3")
    assert _scan(authz_client, "check-in", centre_id, token).status_code == 201
    checked_in = _move_check_in(session, sevadar, days_ago=2)

    assert _scan(authz_client, "check-out", centre_id, token).status_code == 200

    checked_out = session.exec(
        select(AuditLog.created_at).where(AuditLog.action == "qr_credential.check_out")
    ).one()
    last_used = _last_used(authz_client, sevadar)
    assert last_used == _aware(checked_out)
    assert last_used is not None and last_used > checked_in


def test_later_preview_and_lookup_scans_are_not_counted(authz_client, session: Session) -> None:
    centre_id, sevadar, token = _setup(authz_client, session, "LU4")
    assert _scan(authz_client, "check-in", centre_id, token).status_code == 201
    checked_in = _move_check_in(session, sevadar, days_ago=2)

    preview = authz_client.post(f"{API}/qr-credentials/preview", json={"token": token})
    assert preview.status_code == 200, preview.text
    assert _scan(authz_client, "resolve", centre_id, token).status_code == 200

    assert _last_used(authz_client, sevadar) == checked_in


def test_rejected_check_in_is_not_counted(
    authz_client, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    centre_id, sevadar, token = _setup(authz_client, session, "LU5")

    def refuse(**_kwargs: object) -> None:
        raise HTTPException(status_code=409, detail="Already checked in — check out first")

    monkeypatch.setattr(qr_routes, "record_qr_attendance", refuse)
    assert _scan(authz_client, "check-in", centre_id, token).status_code == 409
    assert session.exec(
        select(AuditLog).where(AuditLog.action == "qr_credential.resolve_rejected")
    ).first()

    assert _last_used(authz_client, sevadar) is None


def test_older_card_code_is_not_counted(authz_client, session: Session) -> None:
    centre_id, sevadar, token = _setup(authz_client, session, "LU6")
    assert _scan(authz_client, "check-in", centre_id, token).status_code == 201
    assert _reset(authz_client, sevadar).status_code == 200

    session.expire_all()
    newest = session.exec(
        select(IdCard)
        .where(IdCard.sevadar_id == sevadar.id)
        .order_by(col(IdCard.issued_at).desc())
        .limit(1)
    ).one()
    old_codes = {
        row.card_reference
        for row in session.exec(
            select(SevadarAttendance).where(SevadarAttendance.sevadar_id == sevadar.id)
        )
    }
    assert newest.qr_credential_id not in old_codes

    assert _last_used(authz_client, sevadar) is None


def _face(authz_client, sevadar: Sevadar) -> dict[str, object]:
    res = authz_client.get(f"{API}/id-cards/history", params={"sevadar_id": sevadar.id})
    assert res.status_code == 200, res.text
    face: dict[str, object] = res.json()["card_face"]
    return face


def test_card_face_prints_the_template_label_and_return_address(
    authz_client, session: Session
) -> None:
    centre_id, sevadar, _ = _setup(authz_client, session, "LU7")
    centre = session.get(Centre, centre_id)
    assert centre is not None
    centre.street_address = "1 Main Street"
    centre.suburb = "Carlton"
    centre.postcode = "3053"
    session.add(centre)
    session.commit()

    face = _face(authz_client, sevadar)

    assert face == {
        "sos_label": "SOS",
        "centre_name": "Centre LU7",
        "return_address": ["If lost/found, please return to:", "1 Main Street", "Carlton VIC 3053"],
    }
    assert face["return_address"] == card_return_address(centre, get_approved_template())


def test_card_face_keeps_the_label_when_the_address_is_missing(
    authz_client, session: Session
) -> None:
    _, sevadar, _ = _setup(authz_client, session, "LU8")

    face = _face(authz_client, sevadar)

    assert face["return_address"] == ["If lost/found, please return to:", "", ""]


def _history_body(authz_client, sevadar: Sevadar) -> dict[str, object]:
    res = authz_client.get(f"{API}/id-cards/history", params={"sevadar_id": sevadar.id})
    assert res.status_code == 200, res.text
    body: dict[str, object] = res.json()
    return body


def test_mark_printed_blocked_reason_names_an_inactive_member_or_sevadar(
    authz_client, session: Session
) -> None:
    _, sevadar, _ = _setup(authz_client, session, "LU9")
    assert _history_body(authz_client, sevadar)["mark_printed_blocked_reason"] is None
    expected = (
        "Mark printed cannot be completed because Card Holder (card {card}) is not Active. "
        "Change Card Holder's status to Active on the profile, then try again."
    ).format(card=sevadar.card_id)

    sevadar.status = SevadarStatus.ON_BREAK
    session.add(sevadar)
    session.commit()
    assert _history_body(authz_client, sevadar)["mark_printed_blocked_reason"] == expected

    sevadar.status = SevadarStatus.ACTIVE
    sangat = session.get(Sangat, sevadar.sangat_id)
    assert sangat is not None
    sangat.status = SangatStatus.INACTIVE
    session.add_all([sevadar, sangat])
    session.commit()
    assert _history_body(authz_client, sevadar)["mark_printed_blocked_reason"] == expected


def test_voided_or_deleted_check_in_is_not_counted(authz_client, session: Session) -> None:
    centre_id, sevadar, token = _setup(authz_client, session, "LU10")
    assert _scan(authz_client, "check-in", centre_id, token).status_code == 201
    row = session.exec(
        select(SevadarAttendance).where(SevadarAttendance.sevadar_id == sevadar.id)
    ).one()

    row.void_reason = "Scanned the wrong card"
    session.add(row)
    session.commit()
    assert _last_used(authz_client, sevadar) is None

    row.void_reason = None
    row.deleted_at = utc_now()
    session.add(row)
    session.commit()
    assert _last_used(authz_client, sevadar) is None


def test_last_used_carries_the_utc_zone(authz_client, session: Session) -> None:
    centre_id, sevadar, token = _setup(authz_client, session, "LU11")
    assert _scan(authz_client, "check-in", centre_id, token).status_code == 201

    value = _history_body(authz_client, sevadar)["last_used_at"]

    assert isinstance(value, str)
    assert value.endswith(("Z", "+00:00")), value
