"""Decision 031 — family-owned household address invariants."""

from __future__ import annotations

import pytest
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.family import Family, FamilySangat
from app.models.identifier_alias import ExternalIdentifierAlias, IdentifierType
from app.models.role_enum import Role
from app.models.sangat import Sangat, SangatAddress
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]
API = "/api/v1"


def _make_centre(session: Session, code: str = "MEL") -> Centre:
    centre = Centre(name=f"Centre {code}", code=code, state="VIC")
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _make_user(session: Session, username: str = "family-admin") -> User:
    user = User(username=username, email=f"{username}@sims.org.au")
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _assign(session: Session, user: User, centre_id: str) -> None:
    role_row = session.exec(
        select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)
    ).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def _make_sangat(session: Session, centre_id: str, first_name: str = "Orphan") -> Sangat:
    sangat = Sangat(centre_id=centre_id, first_name=first_name)
    session.add(sangat)
    session.commit()
    session.refresh(sangat)
    return sangat


def test_create_sangat_requires_family_choice(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    missing = authz_client.post(
        f"{API}/sangat",
        json={"centre_id": centre.id, "first_name": "NoFamily"},
    )
    assert missing.status_code == 422, missing.text

    both = authz_client.post(
        f"{API}/sangat",
        json={
            "centre_id": centre.id,
            "first_name": "Both",
            "family_id": "00000000-0000-7000-8000-000000000001",
            "family": {"suburb": "Carlton"},
        },
    )
    assert both.status_code == 422, both.text


def test_create_sangat_with_inline_family_sets_suburb(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    created = authz_client.post(
        f"{API}/sangat",
        json={
            "centre_id": centre.id,
            "first_name": "Inline",
            "family": {"suburb": "Carlton", "state": "VIC", "postcode": "3053"},
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["suburb"] == "Carlton"
    assert body["family_id"]
    link = session.exec(select(FamilySangat).where(FamilySangat.sangat_id == body["id"])).one()
    family = session.get(Family, link.family_id)
    assert family is not None
    assert family.suburb == "Carlton"
    assert family.postcode == "3053"


def test_create_sangat_joins_existing_family(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    family = Family(centre_id=centre.id, suburb="Preston", state="VIC", postcode="3072")
    session.add(family)
    session.commit()
    session.refresh(family)

    created = authz_client.post(
        f"{API}/sangat",
        json={
            "centre_id": centre.id,
            "first_name": "Joiner",
            "family_id": family.id,
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["family_id"] == family.id
    assert body["suburb"] == "Preston"
    alias = session.exec(
        select(ExternalIdentifierAlias).where(
            ExternalIdentifierAlias.entity_type == "family",
            ExternalIdentifierAlias.entity_uuid == family.id,
            ExternalIdentifierAlias.identifier_type == IdentifierType.HUMAN_REF,
        )
    ).one()
    assert alias.external_id.startswith("FAM-")


def test_detail_suburb_comes_from_family_not_person_address(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    sangat = _make_sangat(session, centre.id, "Display")
    family = Family(centre_id=centre.id, suburb="FamilySuburb")
    session.add(family)
    session.flush()
    session.add(FamilySangat(family_id=family.id, sangat_id=sangat.id))
    session.add(
        SangatAddress(
            sangat_id=sangat.id,
            suburb="PersonSuburb",
            is_primary=True,
        )
    )
    session.commit()

    detail = authz_client.get(f"{API}/sangat/{sangat.id}")
    assert detail.status_code == 200, detail.text
    assert detail.json()["suburb"] == "FamilySuburb"


def test_assign_family_join_or_create_with_suburb(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    sangat = _make_sangat(session, centre.id, "Mover")
    existing = Family(centre_id=centre.id, suburb="Existing")
    session.add(existing)
    session.commit()
    session.refresh(existing)

    empty = authz_client.post(f"{API}/sangat/{sangat.id}/family", json={})
    assert empty.status_code == 422, empty.text

    created = authz_client.post(
        f"{API}/sangat/{sangat.id}/family",
        json={"suburb": "Newtown"},
    )
    assert created.status_code == 200, created.text
    assert created.json()["suburb"] == "Newtown"
    first_family_id = created.json()["family_id"]

    joined = authz_client.post(
        f"{API}/sangat/{sangat.id}/family",
        json={"family_id": existing.id},
    )
    assert joined.status_code == 200, joined.text
    assert joined.json()["family_id"] == existing.id
    assert joined.json()["suburb"] == "Existing"
    alias = session.exec(
        select(ExternalIdentifierAlias).where(
            ExternalIdentifierAlias.entity_type == "family",
            ExternalIdentifierAlias.entity_uuid == existing.id,
            ExternalIdentifierAlias.identifier_type == IdentifierType.HUMAN_REF,
        )
    ).one()
    assert alias.external_id.startswith("FAM-")
    assert (
        session.exec(select(FamilySangat).where(FamilySangat.sangat_id == sangat.id))
        .one()
        .family_id
        == existing.id
    )
    assert first_family_id != existing.id


def test_sevadar_register_creates_family_from_suburb(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    missing = authz_client.post(
        f"{API}/sevadars/register",
        json={
            "centre_id": centre.id,
            "first_name": "NoSuburb",
            "gender": "F",
            "status": "ACTIVE",
        },
    )
    assert missing.status_code == 422, missing.text

    created = authz_client.post(
        f"{API}/sevadars/register",
        json={
            "centre_id": centre.id,
            "first_name": "WithSuburb",
            "gender": "F",
            "status": "ACTIVE",
            "suburb": "Brunswick",
        },
    )
    assert created.status_code == 201, created.text
    profile = authz_client.get(f"{API}/sevadars/{created.json()['id']}")
    assert profile.status_code == 200, profile.text
    assert profile.json()["suburb"] == "Brunswick"
    sangat_id = profile.json()["sangat_id"]
    link = session.exec(select(FamilySangat).where(FamilySangat.sangat_id == sangat_id)).one()
    assert session.get(Family, link.family_id).suburb == "Brunswick"
