"""Every sevadar profile gets one DRAFT card row when its card ID is made."""

from __future__ import annotations

import pytest
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.database_centre import DatabaseCentre
from app.models.id_card import IdCard, IdCardEvent, IdCardEventSource, IdCardStatus
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.services.id_cards import create_initial_card
from app.services.pipeline import create_pipeline_for_sangat
from app.services.qr_credentials import issue_qr_credential
from app.tests.card_helpers import give_card, make_sevadar_with_card
from app.tests.test_card_permissions import API, _user_with_codes

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _database_centre(session: Session) -> Centre:
    centre = Centre(name="Melbourne", code="MEL", state="VIC")
    session.add(centre)
    session.flush()
    session.add(DatabaseCentre(centre_id=centre.id))
    session.commit()
    return centre


def _person(session: Session, centre: Centre, name: str = "Asha") -> Sangat:
    sangat = Sangat(
        centre_id=centre.id, first_name=name, last_name="Kaur", gender=GenderEnum.FEMALE
    )
    session.add(sangat)
    session.commit()
    return sangat


def _cards(session: Session, sevadar_id: str) -> list[IdCard]:
    return list(session.exec(select(IdCard).where(IdCard.sevadar_id == sevadar_id)).all())


def _assert_one_draft(session: Session, sevadar_id: str) -> IdCard:
    cards = _cards(session, sevadar_id)
    assert [c.status for c in cards] == [IdCardStatus.DRAFT]
    sevadar = session.get(Sevadar, sevadar_id)
    assert sevadar is not None
    assert sevadar.card_id
    assert cards[0].active_key == sevadar_id
    events = session.exec(select(IdCardEvent).where(IdCardEvent.id_card_id == cards[0].id)).all()
    assert [e.event_type for e in events] == ["ISSUED"]
    return cards[0]


def test_create_sevadar_makes_one_draft_card(authz_client, session: Session) -> None:
    user, centre = _user_with_codes(session, "maker", {"sevadar.read", "sevadar.write"})
    authz_client.set_user(user)
    sangat = _person(session, centre)
    response = authz_client.post(
        f"{API}/sevadars", json={"sangat_id": sangat.id, "status": "Pipeline"}
    )
    assert response.status_code == 201, response.text
    card = _assert_one_draft(session, response.json()["id"])
    audit = session.exec(select(AuditLog).where(AuditLog.entity_id == card.id)).all()
    assert [row.action for row in audit] == ["id_card.issue"]


def test_register_sevadar_makes_one_draft_card(authz_client, session: Session) -> None:
    user, centre = _user_with_codes(session, "maker", {"sevadar.read", "sevadar.write"})
    authz_client.set_user(user)
    response = authz_client.post(
        f"{API}/sevadars/register",
        json={
            "centre_id": centre.id,
            "first_name": "Neha",
            "last_name": "Rao",
            "gender": "FEMALE",
            "suburb": "Carlton",
            "status": "Pipeline",
        },
    )
    assert response.status_code == 201, response.text
    card = _assert_one_draft(session, response.json()["id"])
    assert card.qr_credential_id is not None


def test_pipeline_conversion_makes_one_draft_card(session: Session) -> None:
    user, centre = _user_with_codes(session, "maker", {"sevadar.read", "sevadar.write"})
    session.add(DatabaseCentre(centre_id=centre.id))
    session.commit()
    sangat = _person(session, centre)
    sevadar = create_pipeline_for_sangat(session, sangat.id, centre.id, 1990, "Nurse", user.id)
    session.commit()
    _assert_one_draft(session, sevadar.id)


def test_inactive_profile_still_gets_card(session: Session) -> None:
    centre = _database_centre(session)
    sevadar, card = make_sevadar_with_card(
        session, centre, simsv1_sevadar_id=77, status=SevadarStatus.CLOSED
    )
    assert card.status == IdCardStatus.DRAFT
    assert sevadar.card_id == "377"


def test_create_initial_card_needs_a_card_id(session: Session) -> None:
    centre = _database_centre(session)
    sangat = _person(session, centre)
    sevadar = Sevadar(sangat_id=sangat.id)
    session.add(sevadar)
    session.flush()
    with pytest.raises(ValueError, match="card ID"):
        create_initial_card(
            session,
            sevadar=sevadar,
            centre_id=centre.id,
            actor_id="a",
            source=IdCardEventSource.API,
        )


def test_issue_route_is_gone(authz_client, session: Session) -> None:
    user, centre = _user_with_codes(session, "maker", {"id_cards.write", "id_cards.read"})
    authz_client.set_user(user)
    sevadar, _ = make_sevadar_with_card(session, centre)
    response = authz_client.post(f"{API}/id-cards", json={"sevadar_id": sevadar.id})
    assert response.status_code in (404, 405)


def test_replace_route_is_gone(authz_client, session: Session) -> None:
    user, centre = _user_with_codes(session, "maker", {"id_cards.revoke", "id_cards.read"})
    authz_client.set_user(user)
    _, card = make_sevadar_with_card(session, centre)
    response = authz_client.post(f"{API}/id-cards/{card.id}/replace", json={})
    assert response.status_code in (404, 405)


def test_initial_card_binds_the_active_qr_credential(session: Session) -> None:
    user, centre = _user_with_codes(session, "maker", {"sevadar.read"})
    session.add(DatabaseCentre(centre_id=centre.id))
    session.commit()
    sangat = _person(session, centre)
    sevadar = Sevadar(sangat_id=sangat.id, simsv1_sevadar_id=88)
    session.add(sevadar)
    session.flush()
    issued = issue_qr_credential(
        session, sevadar_id=sevadar.id, centre_id=centre.id, actor_id=user.id
    )
    session.commit()

    card = give_card(session, sevadar, centre.id)

    assert card.qr_credential_id == issued.credential.id


def test_one_sevadar_can_hold_two_card_rows(session: Session) -> None:
    centre = _database_centre(session)
    sevadar, first = make_sevadar_with_card(session, centre, simsv1_sevadar_id=88)
    session.add(
        IdCard(
            centre_id=centre.id,
            sevadar_id=sevadar.id,
            status=IdCardStatus.PRINTED,
            issued_at=first.issued_at,
        )
    )
    session.commit()

    assert len(_cards(session, sevadar.id)) == 2
