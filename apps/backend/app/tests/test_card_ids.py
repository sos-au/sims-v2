"""Canonical sevadar card IDs: generator, create paths and failure mapping."""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.database_centre import DatabaseCentre
from app.models.id_card import IdCard, IdCardStatus
from app.models.qr_credential import QrCredential, QrCredentialStatus
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar
from app.models.waitlist import WaitlistType
from app.services.card_ids import (
    MISSING_STATE_MESSAGE,
    CardIdUnavailable,
    assign_card_id,
    make_card_id,
)
from app.services.identifiers import current_human_references, format_simsv1_card_id
from app.services.pipeline import create_pipeline_for_sangat
from app.tests.test_card_permissions import API, _user_with_codes

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _centre(session: Session, code: str, state: str | None) -> Centre:
    centre = Centre(name=f"{code} centre", code=code, state=state)
    session.add(centre)
    session.commit()
    return centre


def _database_centre(session: Session, centre: Centre) -> None:
    session.add(DatabaseCentre(centre_id=centre.id))
    session.commit()


def _person(session: Session, centre: Centre, name: str = "Asha") -> Sangat:
    sangat = Sangat(
        centre_id=centre.id, first_name=name, last_name="Kaur", gender=GenderEnum.FEMALE
    )
    session.add(sangat)
    session.commit()
    return sangat


def test_v1_sevadar_card_id_is_prefix_plus_v1_number(session: Session) -> None:
    _database_centre(session, _centre(session, "MEL", "VIC"))
    assert make_card_id(session, simsv1_sevadar_id=6914, human_ref=None) == "36914"


def test_new_sevadar_card_id_is_prefix_plus_six_digits(session: Session) -> None:
    _database_centre(session, _centre(session, "MEL", "VIC"))
    assert make_card_id(session, simsv1_sevadar_id=None, human_ref="SVD-MEL-014000") == "3014000"


def test_prefix_comes_from_database_centre_not_person_centre(session: Session) -> None:
    _database_centre(session, _centre(session, "PER", "WA"))
    person_centre = _centre(session, "MEL", "VIC")
    sevadar = Sevadar(sangat_id=_person(session, person_centre).id, simsv1_sevadar_id=12)
    session.add(sevadar)
    session.commit()
    assert assign_card_id(session, sevadar=sevadar) == "612"
    assert make_card_id(session, simsv1_sevadar_id=None, human_ref="SVD-PER-000007") == "6000007"


def test_missing_database_centre_state_raises(session: Session) -> None:
    _database_centre(session, _centre(session, "MEL", None))
    with pytest.raises(
        CardIdUnavailable,
        match="Create sevadar cannot be completed because the database centre has no state",
    ):
        make_card_id(session, simsv1_sevadar_id=1, human_ref=None)
    assert MISSING_STATE_MESSAGE.endswith("of the database centre, then try again.")


def test_unknown_state_has_no_99_fallback() -> None:
    assert format_simsv1_card_id("XX", 12) is None


def test_assign_sets_once_and_refuses_a_change(session: Session) -> None:
    centre = _centre(session, "MEL", "VIC")
    _database_centre(session, centre)
    sevadar = Sevadar(sangat_id=_person(session, centre).id, simsv1_sevadar_id=55)
    session.add(sevadar)
    session.commit()
    assert assign_card_id(session, sevadar=sevadar) == "355"
    assert assign_card_id(session, sevadar=sevadar) == "355"
    sevadar.card_id = "999"
    with pytest.raises(ValueError, match="already set"):
        assign_card_id(session, sevadar=sevadar)


def _expected_card_id(session: Session, sevadar_id: str) -> str:
    ref = current_human_references(session, entity_type="sevadar", entity_uuids=[sevadar_id])[
        sevadar_id
    ]
    return "3" + ref.rsplit("-", 1)[1]


def test_create_sevadar_sets_card_id(authz_client, session: Session) -> None:
    user, centre = _user_with_codes(session, "maker", {"sevadar.read", "sevadar.write"})
    authz_client.set_user(user)
    sangat = _person(session, centre)
    response = authz_client.post(
        f"{API}/sevadars", json={"sangat_id": sangat.id, "status": "Pipeline"}
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["card_id"] == _expected_card_id(session, body["id"])
    assert len(body["card_id"]) == 7


def test_register_sevadar_sets_card_id(authz_client, session: Session) -> None:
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
    body = response.json()
    assert body["card_id"] == _expected_card_id(session, body["id"])


def test_pipeline_record_gets_reference_and_card_id(session: Session) -> None:
    user, centre = _user_with_codes(session, "maker", {"sevadar.read", "sevadar.write"})
    _database_centre(session, centre)
    sangat = _person(session, centre)
    sevadar = create_pipeline_for_sangat(session, sangat.id, centre.id, 1990, "Nurse", user.id)
    refs = current_human_references(session, entity_type="sevadar", entity_uuids=[sevadar.id])
    assert refs[sevadar.id].startswith("SVD-MEL-")
    assert sevadar.card_id == "3" + refs[sevadar.id].rsplit("-", 1)[1]


def test_create_fails_cleanly_without_state(authz_client, session: Session) -> None:
    user, centre = _user_with_codes(session, "maker", {"sevadar.read", "sevadar.write"})
    authz_client.set_user(user)
    centre.state = None
    session.add(centre)
    session.commit()
    sangat = _person(session, centre)
    response = authz_client.post(
        f"{API}/sevadars", json={"sangat_id": sangat.id, "status": "Pipeline"}
    )
    assert response.status_code == 503
    assert response.json()["detail"] == (
        "Create sevadar cannot be completed because the database centre has no state, so SIMS "
        "cannot make a card ID. Ask the system administrator to set the state of the database "
        "centre, then try again."
    )
    assert session.exec(select(Sevadar)).all() == []


def test_concurrent_card_id_clash_returns_409(authz_client, session: Session) -> None:
    user, centre = _user_with_codes(session, "maker", {"sevadar.read", "sevadar.write"})
    authz_client.set_user(user)
    other = _person(session, centre, "Other")
    first = authz_client.post(f"{API}/sevadars", json={"sangat_id": other.id})
    assert first.status_code == 201
    next_sequence = int(first.json()["card_id"][1:]) + 1
    holder = Sevadar(
        sangat_id=_person(session, centre, "Holder").id, card_id=f"3{next_sequence:06d}"
    )
    session.add(holder)
    session.commit()
    sangat = _person(session, centre, "Third")
    response = authz_client.post(f"{API}/sevadars", json={"sangat_id": sangat.id})
    assert response.status_code == 409
    assert response.json()["detail"] == (
        f"Create sevadar cannot be completed because the card ID 3{next_sequence:06d} is "
        "already used by another sevadar. Try again. If this message comes back, ask the "
        "system administrator to check the sevadar number sequence."
    )
    count = session.execute(
        text("SELECT COUNT(*) FROM sevadar WHERE sangat_id = :s"), {"s": sangat.id}
    ).scalar_one()
    assert count == 0


def _create_by_path(path: str, authz_client, session: Session) -> Sevadar:
    user, centre = _user_with_codes(session, "maker", {"sevadar.read", "sevadar.write"})
    authz_client.set_user(user)
    if path == "pipeline":
        sangat = _person(session, centre)
        sevadar = create_pipeline_for_sangat(session, sangat.id, centre.id, 1990, "Nurse", user.id)
        session.commit()
        return sevadar
    if path == "new":
        response = authz_client.post(
            f"{API}/sevadars", json={"sangat_id": _person(session, centre).id, "status": "Pipeline"}
        )
    elif path == "registration":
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
    else:
        raise ValueError(f"unknown path {path}")
    assert response.status_code == 201, response.text
    sevadar = session.get(Sevadar, response.json()["id"])
    assert sevadar is not None
    return sevadar


@pytest.mark.parametrize("path", ["new", "registration", "pipeline"])
def test_every_create_path_makes_card_id_qr_code_and_card_together(
    path: str, authz_client, session: Session
) -> None:
    sevadar = _create_by_path(path, authz_client, session)
    session.refresh(sevadar)
    assert sevadar.card_id == _expected_card_id(session, sevadar.id)
    codes = session.exec(
        select(QrCredential).where(
            QrCredential.sevadar_id == sevadar.id,
            QrCredential.status == QrCredentialStatus.ACTIVE,
        )
    ).all()
    assert len(codes) == 1
    assert codes[0].id_qr_code
    cards = session.exec(select(IdCard).where(IdCard.sevadar_id == sevadar.id)).all()
    assert len(cards) == 1
    assert cards[0].status == IdCardStatus.DRAFT
    assert cards[0].qr_credential_id == codes[0].id


def test_pipeline_record_made_by_sangat_route_can_show_its_qr_code(
    authz_client, session: Session
) -> None:
    user, centre = _user_with_codes(
        session, "maker", {"sangat.read", "sangat.write", "sevadar.read", "id_cards.read"}
    )
    session.add(WaitlistType(code="SATSANG", name="Satsang"))
    session.commit()
    authz_client.set_user(user)
    created = authz_client.post(
        f"{API}/sangat",
        json={
            "centre_id": centre.id,
            "first_name": "Waitlisted",
            "last_name": "Person",
            "gender": "FEMALE",
            "family": {"suburb": "Carlton"},
            "waitlist": {"on_waitlist": True, "birth_year": 1990, "current_occupation": "Nurse"},
        },
    )
    assert created.status_code == 201, created.text
    sevadar = session.exec(select(Sevadar).where(Sevadar.sangat_id == created.json()["id"])).one()
    card = session.exec(select(IdCard).where(IdCard.sevadar_id == sevadar.id)).one()
    response = authz_client.get(f"{API}/id-cards/{card.id}/qr-image")
    assert response.status_code == 200, response.text
    assert response.content.startswith(b"\x89PNG")


def test_pipeline_qr_clash_returns_409_and_saves_no_sevadar(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    user, centre = _user_with_codes(session, "maker", {"sevadar.read", "sevadar.write"})
    _database_centre(session, centre)
    sangat = _person(session, centre)

    def clash(*args: object, **kwargs: object) -> None:
        raise IntegrityError("insert", {}, Exception("clash"))

    monkeypatch.setattr("app.services.pipeline.issue_qr_credential", clash)
    with pytest.raises(HTTPException) as caught:
        create_pipeline_for_sangat(session, sangat.id, centre.id, 1990, "Nurse", user.id)
    assert caught.value.status_code == 409
    assert caught.value.detail == (
        "Add to seva waitlist cannot be completed because another change was saved at the same "
        "moment while the QR code for Asha Kaur was being made. Save again."
    )
    assert session.exec(select(Sevadar).where(Sevadar.sangat_id == sangat.id)).all() == []


def test_sangat_route_qr_clash_returns_409_and_saves_nothing(
    authz_client, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    user, centre = _user_with_codes(session, "maker", {"sangat.read", "sangat.write"})
    session.add(WaitlistType(code="SATSANG", name="Satsang"))
    session.commit()
    authz_client.set_user(user)

    def clash(*args: object, **kwargs: object) -> None:
        raise IntegrityError("insert", {}, Exception("clash"))

    monkeypatch.setattr("app.services.pipeline.issue_qr_credential", clash)
    response = authz_client.post(
        f"{API}/sangat",
        json={
            "centre_id": centre.id,
            "first_name": "Waitlisted",
            "last_name": "Person",
            "gender": "FEMALE",
            "family": {"suburb": "Carlton"},
            "waitlist": {"on_waitlist": True, "birth_year": 1990, "current_occupation": "Nurse"},
        },
    )
    assert response.status_code == 409, response.text
    assert response.json()["detail"] == (
        "Add to seva waitlist cannot be completed because another change was saved at the same "
        "moment while the QR code for Waitlisted Person was being made. Save again."
    )
    assert session.exec(select(Sangat).where(Sangat.first_name == "Waitlisted")).all() == []
    assert session.exec(select(Sevadar)).all() == []
