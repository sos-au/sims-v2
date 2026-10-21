"""Seva Assignments changelist — GET /seva (legacy Seva admin equivalent)."""

from __future__ import annotations

from datetime import date

import pytest
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.seva import Seva, SevaRole, SevaStatus
from app.models.seva_area import Event, EventType, SevaArea
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole

API = "/api/v1/seva"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _make_centre(session: Session, code: str = "SLA") -> Centre:
    centre = Centre(name=f"Centre {code}", code=code, state="VIC")
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _make_user(session: Session, username: str) -> User:
    user = User(username=username, email=f"{username}@sims.org.au")
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _assign(session: Session, user: User, centre_id: str, role: Role = Role.CENTRE_ADMIN) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def _make_sevadar(session: Session, centre_id: str, first_name: str, last_name: str) -> Sevadar:
    sangat = Sangat(
        centre_id=centre_id,
        first_name=first_name,
        last_name=last_name,
        mobile="0400123456",
        gender=GenderEnum.FEMALE,
        birth_year=1985,
    )
    session.add(sangat)
    session.flush()
    sd = Sevadar(sangat_id=sangat.id, status=SevadarStatus.ACTIVE, birth_year=1985)
    session.add(sd)
    session.commit()
    session.refresh(sd)
    return sd


def _taxonomy(session: Session, centre: Centre, suffix: str) -> tuple[Event, SevaArea, SevaArea]:
    et = EventType(code=f"ET-{suffix}", name="Regular")
    cat = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=et.id,
        name="Property",
        code=f"CAT.{suffix}",
        depth=0,
    )
    session.add_all([et, cat])
    session.flush()
    area = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=et.id,
        parent_id=cat.id,
        name="Kitchen",
        code=f"AREA.{suffix}",
        depth=1,
    )
    session.add(area)
    session.flush()
    leaf = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=et.id,
        parent_id=area.id,
        name="Dishwash",
        code=f"LEAF.{suffix}",
        depth=2,
    )
    register_leaf = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=et.id,
        parent_id=area.id,
        name="Attendance Register",
        code=f"REG.{suffix}",
        depth=2,
    )
    event = Event(centre_id=centre.id, event_type_id=et.id, name="Weekly", is_active=True)
    session.add_all([leaf, register_leaf, event])
    session.commit()
    return event, leaf, register_leaf


def _seed(session: Session) -> tuple[Centre, Centre, User, list[str]]:
    centre = _make_centre(session)
    other = _make_centre(session, "SLB")
    user = _make_user(session, "seva-list-admin")
    _assign(session, user, centre.id)
    event, leaf, register_leaf = _taxonomy(session, centre, "SLA")
    other_event, other_leaf, _register = _taxonomy(session, other, "SLB")

    alpha = _make_sevadar(session, centre.id, "Asha", "Alpha")
    beta = _make_sevadar(session, centre.id, "Beta", "Closed")
    outsider = _make_sevadar(session, other.id, "Other", "Centre")

    ids: list[str] = []
    for sevadar, status, start in (
        (alpha, SevaStatus.ACTIVE, date(2024, 1, 10)),
        (beta, SevaStatus.CLOSED, date(2023, 6, 1)),
    ):
        seva = Seva(
            sevadar_id=sevadar.id,
            event_id=event.id,
            seva_area_id=leaf.id,
            role=SevaRole.SEVADAR,
            status=status,
            start_date=start,
            end_date=date(2024, 1, 1) if status is SevaStatus.CLOSED else None,
        )
        session.add(seva)
        session.flush()
        ids.append(seva.id)
    session.add(
        Seva(
            sevadar_id=outsider.id,
            event_id=other_event.id,
            seva_area_id=other_leaf.id,
            role=SevaRole.SEVADAR,
            status=SevaStatus.ACTIVE,
            start_date=date(2024, 2, 1),
        )
    )
    # Admin artefact: must never surface on the changelist or its export.
    session.add(
        Seva(
            sevadar_id=alpha.id,
            event_id=event.id,
            seva_area_id=register_leaf.id,
            role=SevaRole.SEVADAR,
            status=SevaStatus.ACTIVE,
            start_date=date(2024, 3, 1),
        )
    )
    session.commit()
    return centre, other, user, ids


def test_list_paginates_filters_and_scopes(authz_client, session: Session) -> None:
    centre, _other, user, _ids = _seed(session)
    authz_client.set_user(user)

    resp = authz_client.get(API, params={"centre_id": centre.id})
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert payload["total"] == 2
    names = {(row["first_name"], row["status"]) for row in payload["items"]}
    assert names == {("Asha", "ACTIVE"), ("Beta", "CLOSED")}
    row = next(r for r in payload["items"] if r["first_name"] == "Asha")
    assert row["category"] == "Property"
    assert row["area"] == "Kitchen"
    assert row["sub_area"] == "Dishwash"
    assert row["event_name"] == "Weekly"
    assert row["centre_name"] == centre.name
    assert row["start_date"] == "2024-01-10"

    active = authz_client.get(API, params={"centre_id": centre.id, "status": "ACTIVE"})
    assert active.json()["total"] == 1
    assert active.json()["items"][0]["first_name"] == "Asha"

    searched = authz_client.get(API, params={"centre_id": centre.id, "search": "beta"})
    assert searched.json()["total"] == 1

    page = authz_client.get(API, params={"centre_id": centre.id, "limit": 1, "offset": 1})
    assert page.json()["total"] == 2
    assert len(page.json()["items"]) == 1


def test_export_ids_returns_only_selected(authz_client, session: Session) -> None:
    centre, _other, user, ids = _seed(session)
    authz_client.set_user(user)

    resp = authz_client.get(
        f"{API}/export",
        params={"centre_id": centre.id, "ids": ids[0]},
    )
    assert resp.status_code == 200, resp.text
    assert "Asha" in resp.text
    assert "Beta" not in resp.text


def test_attendance_register_hidden_from_list_and_export(authz_client, session: Session) -> None:
    centre, _other, user, _ids = _seed(session)
    authz_client.set_user(user)

    resp = authz_client.get(API, params={"centre_id": centre.id})
    assert resp.status_code == 200, resp.text
    # Alpha carries an extra Attendance Register assignment in the seed.
    assert resp.json()["total"] == 2
    assert all(row["sub_area"] != "Attendance Register" for row in resp.json()["items"])

    exported = authz_client.get(f"{API}/export", params={"centre_id": centre.id})
    assert exported.status_code == 200, exported.text
    assert "Attendance Register" not in exported.text


def test_list_denied_without_read_permission(authz_client, session: Session) -> None:
    centre, _other, _user, _ids = _seed(session)
    stranger = _make_user(session, "seva-list-stranger")
    authz_client.set_user(stranger)

    resp = authz_client.get(API, params={"centre_id": centre.id})
    assert resp.status_code == 403
