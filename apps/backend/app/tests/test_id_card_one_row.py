"""Ruling 62 — the ID Cards list shows one row per sevadar unless statuses are chosen."""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime, timedelta

import pytest
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.id_card import IdCard, IdCardStatus
from app.models.role_enum import Role
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.tests.card_helpers import make_sevadar_with_card

API = "/api/v1/id-cards"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _admin(authz_client, session: Session) -> Centre:
    centre = Centre(name="Centre ONE", code="ONE", state="VIC")
    user = User(username="one-row-admin", email="one-row-admin@sims.org.au")
    session.add_all([centre, user])
    session.commit()
    role = session.exec(select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre.id))
    session.commit()
    authz_client.set_user(user)
    return centre


def _closed_cards(session: Session, card: IdCard, count: int, status: IdCardStatus) -> list[str]:
    base = datetime(2020, 1, 1, tzinfo=UTC)
    ids = []
    for i in range(count):
        extra = IdCard(
            centre_id=card.centre_id,
            sevadar_id=card.sevadar_id,
            status=status,
            issued_at=base + timedelta(days=i),
        )
        session.add(extra)
        session.flush()
        ids.append(extra.id)
    session.commit()
    return ids


def _world(authz_client, session: Session):
    centre = _admin(authz_client, session)
    live_sd, live = make_sevadar_with_card(
        session, centre, first_name="Live", simsv1_sevadar_id=701
    )
    closed_ids = _closed_cards(session, live, 3, IdCardStatus.LOST)
    gone_sd, gone = make_sevadar_with_card(
        session, centre, first_name="Gone", simsv1_sevadar_id=702
    )
    gone.status = IdCardStatus.REVOKED
    gone.active_key = None
    gone.issued_at = datetime(2019, 1, 1, tzinfo=UTC)
    session.add(gone)
    session.commit()
    newest = _closed_cards(session, gone, 2, IdCardStatus.REVOKED)[-1]
    return centre, live_sd, live, closed_ids, gone_sd, newest


def test_default_list_has_one_row_per_sevadar(authz_client, session: Session) -> None:
    centre, live_sd, live, _, gone_sd, newest = _world(authz_client, session)
    body = authz_client.get(API, params={"centre_id": centre.id}).json()
    assert body["total"] == 2
    assert sorted(item["id"] for item in body["items"]) == sorted([live.id, newest])
    page = authz_client.get(API, params={"centre_id": centre.id, "limit": 1, "offset": 1}).json()
    assert page["total"] == 2 and len(page["items"]) == 1


def test_chosen_status_lists_every_matching_record(authz_client, session: Session) -> None:
    centre, _, _, closed_ids, _, _ = _world(authz_client, session)
    body = authz_client.get(API, params={"centre_id": centre.id, "status": "LOST"}).json()
    assert body["total"] == 3
    assert sorted(item["id"] for item in body["items"]) == sorted(closed_ids)


def test_search_and_active_only_keep_one_row(authz_client, session: Session) -> None:
    centre, _, live, _, gone_sd, _ = _world(authz_client, session)
    found = authz_client.get(API, params={"centre_id": centre.id, "q": "Live"}).json()
    assert [item["id"] for item in found["items"]] == [live.id]
    sevadar = session.get(Sevadar, gone_sd.id)
    assert sevadar is not None
    sevadar.status = SevadarStatus.CLOSED
    session.add(sevadar)
    session.commit()
    body = authz_client.get(API, params={"centre_id": centre.id}).json()
    assert body["total"] == 1


def test_profile_path_returns_all_cards(authz_client, session: Session) -> None:
    centre, live_sd, _, _, _, _ = _world(authz_client, session)
    body = authz_client.get(API, params={"centre_id": centre.id, "sevadar_id": live_sd.id}).json()
    assert body["total"] == 4


def test_csv_follows_the_same_rule(authz_client, session: Session) -> None:
    centre, _, _, _, _, _ = _world(authz_client, session)

    def data_rows(params: dict[str, str]) -> list[list[str]]:
        text = authz_client.get(f"{API}/export", params=params).text
        lines = [r for r in csv.reader(io.StringIO(text)) if r and not r[0].startswith("#")]
        return lines[1:]

    assert len(data_rows({"centre_id": centre.id})) == 2
    assert len(data_rows({"centre_id": centre.id, "status": "LOST"})) == 3
