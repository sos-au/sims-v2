"""Sevadar list and export search must match the secondary phone.

``app.services.people_search`` promises identical name+phone semantics across
the sevadar, sangat and waitlist list endpoints. ``apply_search`` defaults
``phone_cols`` to ``["mobile"]``, so a caller that omits the argument silently
loses ``alt_phone`` matching while the sangat and waitlist paths keep it.
"""

from __future__ import annotations

import csv
import io

import pytest
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole

LIST_API = "/api/v1/sevadars"
EXPORT_API = "/api/v1/sevadars/export"

MOBILE = "0400111222"
ALT_PHONE = "0433 987 654"  # stored with spaces — search compares digits-only
ALT_DIGITS = "0433987654"

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _make_centre(session: Session, code: str = "ALT") -> Centre:
    centre = Centre(name=f"Centre {code}", code=code, state="VIC")
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _make_admin(session: Session, username: str, centre_id: str) -> User:
    user = User(username=username, email=f"{username}@sims.org.au")
    session.add(user)
    session.commit()
    session.refresh(user)
    role_row = session.exec(
        select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)
    ).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()
    return user


def _make_sevadar(
    session: Session,
    centre_id: str,
    first_name: str,
    *,
    last_name: str = "Kaur",
    mobile: str | None = None,
    alt_phone: str | None = None,
    simsv1_sevadar_id: int | None = None,
    simsv1_card_id: str | None = None,
) -> Sevadar:
    sangat = Sangat(
        centre_id=centre_id,
        first_name=first_name,
        last_name=last_name,
        mobile=mobile,
        alt_phone=alt_phone,
        gender=GenderEnum.FEMALE,
        birth_year=1985,
    )
    session.add(sangat)
    session.flush()
    sevadar = Sevadar(
        sangat_id=sangat.id,
        status=SevadarStatus.ACTIVE,
        birth_year=1985,
        simsv1_sevadar_id=simsv1_sevadar_id,
        simsv1_card_id=simsv1_card_id,
    )
    session.add(sevadar)
    session.commit()
    session.refresh(sevadar)
    return sevadar


def _seed(session: Session, code: str, username: str) -> tuple[Centre, User, Sevadar, Sevadar]:
    centre = _make_centre(session, code)
    user = _make_admin(session, username, centre.id)
    match = _make_sevadar(
        session,
        centre.id,
        "Harpreet",
        mobile=MOBILE,
        alt_phone=ALT_PHONE,
    )
    other = _make_sevadar(
        session,
        centre.id,
        "Manjit",
        mobile="0455000111",
        alt_phone="0466222333",
    )
    return centre, user, match, other


def test_list_search_matches_alt_phone(authz_client, session: Session) -> None:
    centre, user, match, other = _seed(session, "AL1", "alt-list-admin")

    authz_client.set_user(user)
    resp = authz_client.get(
        LIST_API,
        params={"centre_id": centre.id, "search": ALT_DIGITS},
    )
    assert resp.status_code == 200, resp.text

    body = resp.json()
    returned = {item["id"] for item in body["items"]}
    assert returned == {match.id}
    assert other.id not in returned
    assert body["total"] == 1


def test_list_search_matches_alt_phone_ignoring_punctuation(authz_client, session: Session) -> None:
    """The stored value keeps spaces; the typed value may carry other symbols."""
    centre, user, match, _ = _seed(session, "AL2", "alt-punct-admin")

    authz_client.set_user(user)
    resp = authz_client.get(
        LIST_API,
        params={"centre_id": centre.id, "search": "(0433) 987-654"},
    )
    assert resp.status_code == 200, resp.text
    assert [item["id"] for item in resp.json()["items"]] == [match.id]


def test_list_search_still_matches_mobile(authz_client, session: Session) -> None:
    """Adding alt_phone must not displace the primary mobile match."""
    centre, user, match, other = _seed(session, "AL3", "alt-mobile-admin")

    authz_client.set_user(user)
    resp = authz_client.get(
        LIST_API,
        params={"centre_id": centre.id, "search": MOBILE},
    )
    assert resp.status_code == 200, resp.text
    returned = {item["id"] for item in resp.json()["items"]}
    assert returned == {match.id}
    assert other.id not in returned


def test_list_search_matches_simsv1_number_and_card_id(authz_client, session: Session) -> None:
    centre = _make_centre(session, "ID1")
    user = _make_admin(session, "simsv1-search-admin", centre.id)
    match = _make_sevadar(
        session,
        centre.id,
        "Simsv1",
        simsv1_sevadar_id=42,
        simsv1_card_id="342",
    )
    other = _make_sevadar(session, centre.id, "Other")

    authz_client.set_user(user)
    for search in ("42", "342"):
        resp = authz_client.get(
            LIST_API,
            params={"centre_id": centre.id, "search": search},
        )
        assert resp.status_code == 200, resp.text
        assert [item["id"] for item in resp.json()["items"]] == [match.id]
        assert other.id not in {item["id"] for item in resp.json()["items"]}


def test_export_search_matches_alt_phone(authz_client, session: Session) -> None:
    centre, user, _match, _other = _seed(session, "AL4", "alt-export-admin")

    authz_client.set_user(user)
    resp = authz_client.get(
        EXPORT_API,
        params={"centre_id": centre.id, "search": ALT_DIGITS},
    )
    assert resp.status_code == 200, resp.text

    rows = list(csv.reader(io.StringIO(resp.content.decode("utf-8"))))
    data_rows = [r for r in rows if r and not str(r[0]).startswith("#")]
    header_idx = next(i for i, r in enumerate(data_rows) if r and r[0] == "SIMSv1_Sevadar_ID")
    body_rows = data_rows[header_idx + 1 :]

    # The trailing id column masks an unallocated human reference, so the row is
    # identified by name instead.
    assert [r[2] for r in body_rows] == ["Harpreet"]
