"""Mark printed: first prints, reprints, print format, reprint reason and the status filter."""

from __future__ import annotations

import csv
import io

import pytest
from sqlmodel import Session, col, select

from app.core.time import utc_now
from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.database_centre import DatabaseCentre
from app.models.id_card import (
    IdCard,
    IdCardEvent,
    IdCardOutputFormat,
    IdCardStatus,
)
from app.models.qr_credential import QrCredential, QrCredentialKind, QrCredentialStatus
from app.models.role_enum import Role
from app.models.sangat import Sangat, SangatStatus
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.tests.card_helpers import download_card, make_sevadar_with_card, v1_print

API = "/api/v1/id-cards"
LIVE = {"DRAFT", "PRINTED", "ACTIVE", "DAMAGED"}
PRINT_EVENTS = ("MARKED_PRINTED", "REPRINTED")
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _name_and_card_id(session: Session, card: IdCard) -> tuple[str, str]:
    sevadar = session.get(Sevadar, card.sevadar_id)
    assert sevadar is not None and sevadar.card_id is not None
    sangat = session.get(Sangat, sevadar.sangat_id)
    assert sangat is not None
    return f"{sangat.first_name} {sangat.last_name}", sevadar.card_id


def _label(session: Session, card: IdCard) -> str:
    name, card_id = _name_and_card_id(session, card)
    return f"{name} (card {card_id})"


def _their_card(session: Session, card: IdCard) -> str:
    name, card_id = _name_and_card_id(session, card)
    return f"{name}'s card (card {card_id})"


def _signed_in(authz_client, session: Session, code: str) -> Centre:
    centre = Centre(name=f"Centre {code}", code=code, state="VIC")
    session.add(centre)
    session.flush()
    session.add(DatabaseCentre(centre_id=centre.id))
    user = User(username=f"print-{code.lower()}", email=f"print-{code.lower()}@sims.org.au")
    session.add(user)
    session.flush()
    role = session.exec(select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre.id))
    session.commit()
    session.refresh(centre)
    session.refresh(user)
    authz_client.set_user(user)
    return centre


def _with_qr(session: Session, card: IdCard, code: str = "qr-one") -> str:
    credential = QrCredential(
        sevadar_id=card.sevadar_id,
        centre_id=card.centre_id,
        id_qr_code=code,
        kind=QrCredentialKind.OPAQUE,
        status=QrCredentialStatus.ACTIVE,
        issued_at=utc_now(),
    )
    session.add(credential)
    session.flush()
    card.qr_credential_id = credential.id
    session.add(card)
    session.commit()
    return credential.id


def _set_status(session: Session, card: IdCard, value: str) -> None:
    card.status = IdCardStatus(value)
    card.active_key = card.sevadar_id if value in LIVE else None
    session.add(card)
    session.commit()


def _mark(authz_client, card_id: str, **body):
    return authz_client.post(f"{API}/{card_id}/transition", json={"to_status": "PRINTED", **body})


def _bulk_mark(authz_client, card_ids: list[str], **body):
    return authz_client.post(
        f"{API}/bulk-transition",
        json={"card_ids": card_ids, "to_status": "PRINTED", **body},
    )


def _print_events(session: Session, card_id: str) -> list[IdCardEvent]:
    session.expire_all()
    return list(
        session.exec(
            select(IdCardEvent)
            .where(
                IdCardEvent.id_card_id == card_id,
                col(IdCardEvent.event_type).in_(PRINT_EVENTS),
            )
            .order_by(col(IdCardEvent.occurred_at).desc(), col(IdCardEvent.id).desc())
        ).all()
    )


def _status(session: Session, card_id: str) -> str:
    session.expire_all()
    card = session.get(IdCard, card_id)
    assert card is not None
    return str(card.status)


def test_first_mark_records_printed_with_download_format(authz_client, session: Session) -> None:
    centre = _signed_in(authz_client, session, "PRA")
    _, card = make_sevadar_with_card(session, centre)
    qr_id = _with_qr(session, card)
    download_card(session, card, IdCardOutputFormat.PAPER_PDF)

    res = _mark(authz_client, card.id)

    assert res.status_code == 200, res.text
    [ev] = _print_events(session, card.id)
    assert ev.event_type == "MARKED_PRINTED" and ev.print_format == "PDF"
    assert _status(session, card.id) == "PRINTED"
    assert ev.same_qr_code is None
    assert ev.qr_credential_id == qr_id
    assert ev.reason_code is None


def test_mark_without_download_needs_format(authz_client, session: Session) -> None:
    centre = _signed_in(authz_client, session, "PRB")
    _, card = make_sevadar_with_card(session, centre)

    res = _mark(authz_client, card.id)

    assert res.status_code == 422, res.text
    assert res.json()["detail"] == (
        "Mark printed cannot be completed because SIMS does not know whether "
        f"{_their_card(session, card)} was printed as PDF or for Badgy. "
        "Choose PDF, Badgy or Not known, then try again."
    )
    assert _print_events(session, card.id) == []
    assert _status(session, card.id) == "DRAFT"


def test_mark_without_download_records_unknown_format(authz_client, session: Session) -> None:
    centre = _signed_in(authz_client, session, "PRC")
    _, card = make_sevadar_with_card(session, centre)

    res = _mark(authz_client, card.id, print_format="UNKNOWN")

    assert res.status_code == 200, res.text
    [ev] = _print_events(session, card.id)
    assert ev.event_type == "MARKED_PRINTED"
    assert ev.print_format == "UNKNOWN"


def test_download_counts_only_once(authz_client, session: Session) -> None:
    centre = _signed_in(authz_client, session, "PRD")
    _, card = make_sevadar_with_card(session, centre)
    download_card(session, card, IdCardOutputFormat.PAPER_PDF)
    assert _mark(authz_client, card.id).status_code == 200

    again = _mark(authz_client, card.id, reprint_reason_code="DAMAGED")

    assert again.status_code == 422, again.text
    assert again.json()["detail"] == (
        "Mark printed cannot be completed because SIMS does not know whether "
        f"{_their_card(session, card)} was printed as PDF or for Badgy. "
        "Choose PDF, Badgy or Not known, then try again."
    )
    assert len(_print_events(session, card.id)) == 1


def test_reprint_same_code_needs_reason(authz_client, session: Session) -> None:
    centre = _signed_in(authz_client, session, "PRE")
    _, card = make_sevadar_with_card(session, centre)
    _with_qr(session, card)
    assert _mark(authz_client, card.id, print_format="PDF").status_code == 200

    missing = _mark(authz_client, card.id, print_format="PDF")
    other = _mark(authz_client, card.id, print_format="PDF", reprint_reason_code="OTHER")
    blank = _mark(
        authz_client,
        card.id,
        print_format="PDF",
        reprint_reason_code="OTHER",
        reprint_reason="   ",
    )

    assert missing.status_code == 422, missing.text
    assert missing.json()["detail"] == (
        f"Mark printed cannot be completed because {_their_card(session, card)} was printed "
        "before, so this is a reprint and needs a reason. Choose Damaged or Other, "
        "then try again."
    )
    for res in (other, blank):
        assert res.status_code == 422, res.text
        assert res.json()["detail"] == (
            "Mark printed cannot be completed because the reprint reason is Other but no "
            "reason was typed. Type the reason, then try again."
        )
    assert len(_print_events(session, card.id)) == 1


def test_reprint_records_same_qr_and_keeps_given_status(authz_client, session: Session) -> None:
    centre = _signed_in(authz_client, session, "PRF")
    _, card = make_sevadar_with_card(session, centre)
    qr_id = _with_qr(session, card)
    assert _mark(authz_client, card.id, print_format="PDF").status_code == 200
    handover = authz_client.post(
        f"{API}/{card.id}/transition",
        json={"to_status": "ACTIVE", "handover": {"handed_to": "SELF"}},
    )
    assert handover.status_code == 200, handover.text
    download_card(session, card, IdCardOutputFormat.BADGY_XLSX)

    res = _mark(authz_client, card.id, reprint_reason_code="DAMAGED")

    assert res.status_code == 200, res.text
    ev = _print_events(session, card.id)[0]
    assert ev.event_type == "REPRINTED" and ev.same_qr_code is True
    assert _status(session, card.id) == "ACTIVE"
    assert ev.print_format == "BADGY"
    assert ev.reason_code == "DAMAGED"
    assert ev.qr_credential_id == qr_id


def test_old_damaged_row_mark_printed_sets_printed(authz_client, session: Session) -> None:
    centre = _signed_in(authz_client, session, "PRG")
    _, card = make_sevadar_with_card(session, centre)
    qr_id = _with_qr(session, card)
    _set_status(session, card, "DAMAGED")
    v1_print(session, card)

    res = _mark(authz_client, card.id, print_format="BADGY", reprint_reason_code="DAMAGED")

    assert res.status_code == 200, res.text
    assert _status(session, card.id) == "PRINTED"
    ev = _print_events(session, card.id)[0]
    assert ev.event_type == "REPRINTED"
    assert ev.same_qr_code is True
    assert ev.print_format == "BADGY"
    assert ev.qr_credential_id == qr_id


def test_print_on_new_card_row_records_new_qr(authz_client, session: Session) -> None:
    centre = _signed_in(authz_client, session, "PRH")
    sevadar, old_card = make_sevadar_with_card(session, centre)
    _with_qr(session, old_card, "qr-old")
    v1_print(session, old_card)
    _set_status(session, old_card, "LOST")
    new_card = IdCard(
        centre_id=centre.id,
        sevadar_id=sevadar.id,
        status=IdCardStatus.DRAFT,
        issued_at=utc_now(),
        replaces_id=old_card.id,
        active_key=sevadar.id,
    )
    session.add(new_card)
    session.commit()
    _with_qr(session, new_card, "qr-new")

    res = _mark(
        authz_client,
        new_card.id,
        print_format="PDF",
        reprint_reason_code="OTHER",
        reprint_reason="Card lost at the venue",
    )

    assert res.status_code == 200, res.text
    [ev] = _print_events(session, new_card.id)
    assert ev.event_type == "REPRINTED"
    assert ev.same_qr_code is False
    assert ev.reason_code == "OTHER"
    assert ev.reason == "Card lost at the venue"
    assert _status(session, new_card.id) == "PRINTED"


@pytest.mark.parametrize("closed", ["REVOKED", "LOST"])
def test_mark_printed_on_closed_row_is_refused(authz_client, session: Session, closed: str) -> None:
    centre = _signed_in(authz_client, session, f"PRI-{closed}")
    _, card = make_sevadar_with_card(session, centre)
    _set_status(session, card, closed)

    res = _mark(authz_client, card.id, print_format="PDF")

    assert res.status_code == 409, res.text
    label = {"REVOKED": "Revoked", "LOST": "Lost"}[closed]
    assert res.json()["detail"] == (
        f"Mark printed cannot be completed because {_their_card(session, card)} is {label}, "
        "so it is no longer the current card. "
        f"Open {_name_and_card_id(session, card)[0]}'s profile and mark the current card, "
        "then try again."
    )
    assert _print_events(session, card.id) == []
    assert _status(session, card.id) == closed


def test_bulk_with_one_closed_row_writes_nothing(authz_client, session: Session) -> None:
    centre = _signed_in(authz_client, session, "PRJ")
    _, live = make_sevadar_with_card(session, centre, first_name="Live", simsv1_sevadar_id=5001)
    _, closed = make_sevadar_with_card(session, centre, first_name="Closed", simsv1_sevadar_id=5002)
    _set_status(session, closed, "CANCELLED")

    res = _bulk_mark(authz_client, [live.id, closed.id], print_format="PDF")

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == (
        "Mark printed cannot be completed for 1 of the 2 selected cards. "
        f"{_label(session, closed)}: Cancelled. No cards were changed. "
        "Remove these cards from your selection. Then try again."
    )
    assert _print_events(session, live.id) == []
    assert _print_events(session, closed.id) == []
    assert _status(session, live.id) == "DRAFT"


def test_bulk_one_reason_for_all_reprints_none_for_first_prints(
    authz_client, session: Session
) -> None:
    centre = _signed_in(authz_client, session, "PRK")
    _, first = make_sevadar_with_card(session, centre, first_name="First", simsv1_sevadar_id=5101)
    _, again_a = make_sevadar_with_card(
        session, centre, first_name="AgainA", simsv1_sevadar_id=5102
    )
    _, again_b = make_sevadar_with_card(
        session, centre, first_name="AgainB", simsv1_sevadar_id=5103
    )
    download_card(session, first, IdCardOutputFormat.BADGY_XLSX)
    v1_print(session, again_a)
    v1_print(session, again_b)
    ids = [first.id, again_a.id, again_b.id]

    refused = _bulk_mark(authz_client, ids, print_format="PDF")

    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"] == (
        "Mark printed cannot be completed for 2 of the 3 selected cards. "
        f"{_label(session, again_a)}: reprint needs a reason. "
        f"{_label(session, again_b)}: reprint needs a reason. "
        "No cards were changed. Choose Damaged or Other as the reprint reason. Then try again."
    )
    assert _print_events(session, first.id) == []
    assert _status(session, first.id) == "DRAFT"

    res = _bulk_mark(
        authz_client,
        ids,
        print_format="PDF",
        reprint_reason_code="OTHER",
        reprint_reason="Faded ink",
    )

    assert res.status_code == 200, res.text
    [first_ev] = _print_events(session, first.id)
    assert first_ev.event_type == "MARKED_PRINTED"
    assert first_ev.reason_code is None
    assert first_ev.print_format == "BADGY"
    for card_id in (again_a.id, again_b.id):
        ev = _print_events(session, card_id)[0]
        assert ev.event_type == "REPRINTED"
        assert (ev.reason_code, ev.reason, ev.print_format) == ("OTHER", "Faded ink", "PDF")
        assert _status(session, card_id) == "PRINTED"


def test_mark_printed_refuses_non_active_sevadar(authz_client, session: Session) -> None:
    centre = _signed_in(authz_client, session, "PRN")
    _, live = make_sevadar_with_card(session, centre, first_name="Live", simsv1_sevadar_id=5301)
    _, paused = make_sevadar_with_card(
        session,
        centre,
        first_name="Paused",
        simsv1_sevadar_id=5302,
        status=SevadarStatus.ON_BREAK,
    )

    single = _mark(authz_client, paused.id, print_format="PDF")
    bulk = _bulk_mark(authz_client, [live.id, paused.id], print_format="PDF")

    name = "Paused Holder"
    card_id = _name_and_card_id(session, paused)[1]
    fix = f"Change {name}'s status to Active on the profile, then try again."
    assert single.status_code == 409, single.text
    assert single.json()["detail"] == (
        f"Mark printed cannot be completed because {name} (card {card_id}) is not Active. {fix}"
    )
    assert bulk.status_code == 409, bulk.text
    assert bulk.json()["detail"] == (
        "Mark printed cannot be completed for 1 of the 2 selected cards. "
        f"{name} (card {card_id}): not Active. No cards were changed. "
        "Remove these cards from your selection. Then try again."
    )
    assert _print_events(session, live.id) == []
    assert _print_events(session, paused.id) == []
    assert _status(session, live.id) == "DRAFT"


def test_bulk_reason_is_optional_for_print_and_handover_only(
    authz_client, session: Session
) -> None:
    centre = _signed_in(authz_client, session, "PRQ")
    _, card = make_sevadar_with_card(session, centre)

    printed = _bulk_mark(authz_client, [card.id], print_format="PDF")
    handover = authz_client.post(
        f"{API}/bulk-transition",
        json={"card_ids": [card.id], "to_status": "ACTIVE", "handover": {"handed_to": "SELF"}},
    )
    revoke = authz_client.post(
        f"{API}/bulk-transition", json={"card_ids": [card.id], "to_status": "REVOKED"}
    )
    blank_revoke = authz_client.post(
        f"{API}/bulk-transition",
        json={"card_ids": [card.id], "to_status": "REVOKED", "reason": "   "},
    )

    assert printed.status_code == 200, printed.text
    [ev] = _print_events(session, card.id)
    assert ev.reason is None
    assert handover.status_code == 200, handover.text
    for res in (revoke, blank_revoke):
        assert res.status_code == 422, res.text
    assert _status(session, card.id) == "ACTIVE"


def _csv_names(body: bytes) -> set[str]:
    rows = [r for r in csv.reader(io.StringIO(body.decode("utf-8"))) if r and r[0][:1] != "#"]
    header = next(i for i, r in enumerate(rows) if r[0] == "Card ID")
    return {r[3] for r in rows[header + 1 :]}


def test_list_filters_several_statuses_and_hides_non_active(authz_client, session: Session) -> None:
    centre = _signed_in(authz_client, session, "PRL")
    _, draft = make_sevadar_with_card(session, centre, first_name="Draft", simsv1_sevadar_id=5201)
    _, printed = make_sevadar_with_card(
        session, centre, first_name="Printed", simsv1_sevadar_id=5202
    )
    _, given = make_sevadar_with_card(session, centre, first_name="Given", simsv1_sevadar_id=5203)
    paused_sd, paused = make_sevadar_with_card(
        session,
        centre,
        first_name="Paused",
        simsv1_sevadar_id=5204,
        status=SevadarStatus.ON_BREAK,
    )
    _set_status(session, printed, "PRINTED")
    _set_status(session, given, "ACTIVE")
    _set_status(session, paused, "PRINTED")
    two = {"centre_id": centre.id, "status": ["DRAFT", "PRINTED"]}

    listed = authz_client.get(API, params=two)
    every = authz_client.get(API, params={"centre_id": centre.id})
    profile = authz_client.get(API, params={"centre_id": centre.id, "sevadar_id": paused_sd.id})
    exported = authz_client.get(f"{API}/export", params=two)

    assert listed.status_code == 200, listed.text
    assert listed.json()["total"] == 2
    assert {item["id"] for item in listed.json()["items"]} == {draft.id, printed.id}
    assert {item["id"] for item in every.json()["items"]} == {draft.id, printed.id, given.id}
    assert [item["id"] for item in profile.json()["items"]] == [paused.id]
    assert exported.status_code == 200, exported.text
    assert _csv_names(exported.content) == {"Draft", "Printed"}
    paused_record = session.get(Sevadar, paused_sd.id)
    assert paused_record is not None and paused_record.status == SevadarStatus.ON_BREAK


@pytest.mark.parametrize("target", ["DAMAGED", "RETURNED", "DRAFT", "LOST"])
def test_transition_to_damaged_or_returned_is_refused(
    authz_client, session: Session, target: str
) -> None:
    centre = _signed_in(authz_client, session, f"PRM-{target}")
    _, card = make_sevadar_with_card(session, centre)
    _set_status(session, card, "ACTIVE")

    res = authz_client.post(
        f"{API}/{card.id}/transition",
        json={"to_status": target, "reason": "Card came back."},
    )

    assert res.status_code == 409, res.text
    assert _status(session, card.id) == "ACTIVE"


def test_reprint_other_puts_the_typed_reason_in_the_audit_row(
    authz_client, session: Session
) -> None:
    centre = _signed_in(authz_client, session, "PRA")
    _, card = make_sevadar_with_card(session, centre)
    _with_qr(session, card)
    assert _mark(authz_client, card.id, print_format="PDF").status_code == 200

    res = _mark(
        authz_client,
        card.id,
        print_format="PDF",
        reprint_reason_code="OTHER",
        reprint_reason="  Ink smudged  ",
    )

    assert res.status_code == 200, res.text
    rows = session.exec(
        select(AuditLog).where(
            AuditLog.entity_id == card.id, AuditLog.action == "id_card.transition"
        )
    ).all()
    assert [row.reason for row in rows][-1] == "Ink smudged"


def _reset_card(authz_client, sevadar_id: str, code: str, reason: str | None = None) -> str:
    body = {"reason_code": code, **({"reason": reason} if reason else {})}
    res = authz_client.post(f"/api/v1/sevadars/{sevadar_id}/qr-code/regenerate", json=body)
    assert res.status_code == 200, res.text
    cards = authz_client.get(API, params={"sevadar_id": sevadar_id}).json()["items"]
    return next(card["id"] for card in cards if card["status"] == "DRAFT")


def _printed_card_with_code(session: Session, centre: Centre, first_name: str, v1_id: int):
    sevadar, card = make_sevadar_with_card(
        session, centre, first_name=first_name, simsv1_sevadar_id=v1_id
    )
    _with_qr(session, card, f"qr-{first_name.lower()}")
    v1_print(session, card)
    return sevadar, card


@pytest.mark.parametrize(
    ("reset_code", "typed", "expected"),
    [
        ("CARD_DAMAGED_RETURNED", None, ("DAMAGED", "Card damaged and returned")),
        ("CARD_LOST", None, ("OTHER", "Card lost")),
        ("OTHER", "Chewed by the dog", ("OTHER", "Chewed by the dog")),
    ],
)
def test_first_print_after_reset_records_the_reset_reason(
    authz_client, session: Session, reset_code: str, typed: str | None, expected: tuple[str, str]
) -> None:
    centre = _signed_in(authz_client, session, f"PRR{reset_code[:3]}")
    sevadar, _ = _printed_card_with_code(session, centre, "Reset", 5201)
    new_id = _reset_card(authz_client, sevadar.id, reset_code, typed)
    assert authz_client.get(f"{API}/{new_id}").json()["auto_reprint_reason"] == expected[1]

    res = _mark(authz_client, new_id, print_format="PDF")

    assert res.status_code == 200, res.text
    [ev] = _print_events(session, new_id)
    assert ev.event_type == "REPRINTED"
    assert (ev.reason_code, ev.reason, ev.same_qr_code) == (*expected, False)
    assert authz_client.get(f"{API}/{new_id}").json()["auto_reprint_reason"] is None


def test_first_print_after_issue_new_records_the_new_card_reason(
    authz_client, session: Session
) -> None:
    centre = _signed_in(authz_client, session, "PRNI")
    _, card = _printed_card_with_code(session, centre, "Issued", 5202)
    revoke = {"to_status": "REVOKED", "reason": "Lost at the gate"}
    assert authz_client.post(f"{API}/{card.id}/transition", json=revoke).status_code == 200
    issued = authz_client.post(f"{API}/{card.id}/issue-new", json={"reason": "Sevadar asked"})
    new_id = issued.json()["id"]
    assert issued.json()["auto_reprint_reason"] == "New card issued: Sevadar asked"

    res = _mark(authz_client, new_id, print_format="BADGY")

    assert res.status_code == 200, res.text
    [ev] = _print_events(session, new_id)
    assert (ev.event_type, ev.reason_code, ev.reason) == (
        "REPRINTED",
        "OTHER",
        "New card issued: Sevadar asked",
    )
    history = authz_client.get(f"{API}/history", params={"sevadar_id": card.sevadar_id}).json()
    reprint = next(item for item in history["items"] if item["event_type"] == "REPRINTED")
    assert (reprint["reason_code"], reprint["reason"]) == (
        "OTHER",
        "New card issued: Sevadar asked",
    )
    assert history["counts"]["reprinted"] == 1


def test_later_print_of_a_reset_card_needs_a_reason(authz_client, session: Session) -> None:
    centre = _signed_in(authz_client, session, "PRRL")
    sevadar, _ = _printed_card_with_code(session, centre, "Later", 5203)
    new_id = _reset_card(authz_client, sevadar.id, "CARD_LOST")
    assert _mark(authz_client, new_id, print_format="PDF").status_code == 200

    again = _mark(authz_client, new_id, print_format="PDF")

    assert again.status_code == 422, again.text
    assert "this is a reprint and needs a reason" in again.json()["detail"]


def test_never_printed_sevadar_gets_a_plain_first_print_after_reset(
    authz_client, session: Session
) -> None:
    centre = _signed_in(authz_client, session, "PRRF")
    sevadar, card = make_sevadar_with_card(session, centre, first_name="Fresh")
    _with_qr(session, card)
    new_id = _reset_card(authz_client, sevadar.id, "CARD_LOST")
    assert authz_client.get(f"{API}/{new_id}").json()["auto_reprint_reason"] is None

    res = _mark(authz_client, new_id, print_format="PDF")

    assert res.status_code == 200, res.text
    [ev] = _print_events(session, new_id)
    assert (ev.event_type, ev.reason_code, ev.reason) == ("MARKED_PRINTED", None, None)


def test_bulk_reason_applies_only_to_reprints_without_an_automatic_reason(
    authz_client, session: Session
) -> None:
    centre = _signed_in(authz_client, session, "PRRB")
    reset_sevadar, _ = _printed_card_with_code(session, centre, "Auto", 5204)
    auto_id = _reset_card(authz_client, reset_sevadar.id, "CARD_LOST")
    _, again = _printed_card_with_code(session, centre, "Again", 5205)
    _, first = make_sevadar_with_card(session, centre, first_name="First", simsv1_sevadar_id=5206)
    ids = [auto_id, again.id, first.id]

    refused = _bulk_mark(authz_client, ids, print_format="PDF")

    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"] == (
        "Mark printed cannot be completed for 1 of the 3 selected cards. "
        f"{_label(session, again)}: reprint needs a reason. "
        "No cards were changed. Choose Damaged or Other as the reprint reason. Then try again."
    )

    res = _bulk_mark(authz_client, ids, print_format="PDF", reprint_reason_code="DAMAGED")

    assert res.status_code == 200, res.text
    newest = {card_id: _print_events(session, card_id)[0] for card_id in ids}
    reasons = {key: (ev.event_type, ev.reason_code, ev.reason) for key, ev in newest.items()}
    assert reasons == {
        auto_id: ("REPRINTED", "OTHER", "Card lost"),
        again.id: ("REPRINTED", "DAMAGED", "Damaged"),
        first.id: ("MARKED_PRINTED", None, None),
    }


def test_mark_printed_refuses_member_who_is_not_active(authz_client, session: Session) -> None:
    centre = _signed_in(authz_client, session, "PRM")
    sevadar, card = make_sevadar_with_card(
        session, centre, first_name="Left", last_name="Member", simsv1_sevadar_id=5310
    )
    sangat = session.get(Sangat, sevadar.sangat_id)
    assert sangat is not None
    sangat.status = SangatStatus.LEFT_COUNTRY
    session.add(sangat)
    session.commit()

    res = _mark(authz_client, card.id, print_format="PDF")

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == (
        f"Mark printed cannot be completed because {_label(session, card)} is not Active. "
        "Change Left Member's status to Active on the profile, then try again."
    )
    assert _print_events(session, card.id) == []


def test_bulk_with_one_card_reads_as_a_single_refusal(authz_client, session: Session) -> None:
    centre = _signed_in(authz_client, session, "PRS")
    _, paused = make_sevadar_with_card(
        session,
        centre,
        first_name="Paused",
        last_name="Single",
        simsv1_sevadar_id=5311,
        status=SevadarStatus.ON_BREAK,
    )
    _, draft = make_sevadar_with_card(
        session, centre, first_name="Draft", last_name="Single", simsv1_sevadar_id=5312
    )

    mark = _bulk_mark(authz_client, [paused.id], print_format="PDF")
    given = authz_client.post(
        f"{API}/bulk-transition",
        json={"card_ids": [draft.id], "to_status": "ACTIVE", "handover": {"handed_to": "SELF"}},
    )

    assert mark.status_code == 409, mark.text
    assert mark.json()["detail"] == (
        f"Mark printed cannot be completed because {_label(session, paused)} is not Active. "
        "Change Paused Single's status to Active on the profile, then try again."
    )
    assert given.status_code == 409, given.text
    assert given.json()["detail"] == (
        f"Given to sevadar cannot be completed because {_their_card(session, draft)} is "
        "Not printed, and a card must be Printed before it is handed over. "
        "Mark the card printed first, then try again."
    )
