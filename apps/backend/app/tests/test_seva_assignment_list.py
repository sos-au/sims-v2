"""Seva Assignments changelist — GET /seva (legacy Seva admin equivalent)."""

from __future__ import annotations

from datetime import date

import pytest
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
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


def _make_sevadar(
    session: Session,
    centre_id: str,
    first_name: str,
    last_name: str,
    status: SevadarStatus = SevadarStatus.ACTIVE,
) -> Sevadar:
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
    sd = Sevadar(sangat_id=sangat.id, status=status, birth_year=1985)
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


# ---------------------------------------------------------------------------
# Atomic bulk assign / finish (legacy all-or-nothing semantics)
# ---------------------------------------------------------------------------


def _bulk_seed(session: Session):
    centre = _make_centre(session, "BLK")
    user = _make_user(session, "seva-bulk-admin")
    _assign(session, user, centre.id)
    event, leaf, _register = _taxonomy(session, centre, "BLK")
    good1 = _make_sevadar(session, centre.id, "Good", "One")
    good2 = _make_sevadar(session, centre.id, "Good", "Two")
    inactive = _make_sevadar(session, centre.id, "Ina", "Ctive", status=SevadarStatus.ON_BREAK)
    return centre, user, event, leaf, good1, good2, inactive


def _seva_count(session: Session) -> int:
    return len(session.exec(select(Seva)).all())


def _audit_count(session: Session, action: str) -> int:
    return len(session.exec(select(AuditLog).where(AuditLog.action == action)).all())


def test_bulk_assign_creates_all_in_one_commit(authz_client, session: Session) -> None:
    _centre, user, event, leaf, good1, good2, _inactive = _bulk_seed(session)
    authz_client.set_user(user)

    resp = authz_client.post(
        f"{API}/bulk-assign",
        json={
            "sevadar_ids": [good1.id, good2.id],
            "event_id": event.id,
            "seva_area_id": leaf.id,
            "role": "SEVADAR",
            "start_date": "2026-02-01",
        },
    )
    assert resp.status_code == 201, resp.text
    assert len(resp.json()) == 2
    assert all(row["status"] == "ACTIVE" for row in resp.json())
    assert _seva_count(session) == 2
    assert _audit_count(session, "seva.create") == 2


def test_bulk_assign_rolls_back_everything_when_one_ineligible(
    authz_client, session: Session
) -> None:
    _centre, user, event, leaf, good1, good2, inactive = _bulk_seed(session)
    authz_client.set_user(user)

    resp = authz_client.post(
        f"{API}/bulk-assign",
        json={
            "sevadar_ids": [good1.id, inactive.id, good2.id],
            "event_id": event.id,
            "seva_area_id": leaf.id,
            "role": "SEVADAR",
            "start_date": "2026-02-01",
        },
    )
    assert resp.status_code == 422, resp.text
    assert inactive.id in resp.json()["detail"]
    # All-or-nothing: no seva rows and no audit rows survive.
    assert _seva_count(session) == 0
    assert _audit_count(session, "seva.create") == 0


def test_bulk_assign_rejects_duplicate_sevadars(authz_client, session: Session) -> None:
    _centre, user, event, leaf, good1, _good2, _inactive = _bulk_seed(session)
    authz_client.set_user(user)

    resp = authz_client.post(
        f"{API}/bulk-assign",
        json={
            "sevadar_ids": [good1.id, good1.id],
            "event_id": event.id,
            "seva_area_id": leaf.id,
        },
    )
    assert resp.status_code == 422, resp.text
    assert _seva_count(session) == 0


def _make_active_seva(session: Session, sevadar_id: str, event_id: str, leaf_id: str) -> Seva:
    seva = Seva(
        sevadar_id=sevadar_id,
        event_id=event_id,
        seva_area_id=leaf_id,
        role=SevaRole.SEVADAR,
        status=SevaStatus.ACTIVE,
        start_date=date(2025, 1, 1),
    )
    session.add(seva)
    session.commit()
    session.refresh(seva)
    return seva


def test_bulk_finish_closes_all(authz_client, session: Session) -> None:
    _centre, user, event, leaf, good1, good2, _inactive = _bulk_seed(session)
    authz_client.set_user(user)
    seva1 = _make_active_seva(session, good1.id, event.id, leaf.id)
    seva2 = _make_active_seva(session, good2.id, event.id, leaf.id)

    resp = authz_client.post(
        f"{API}/bulk-finish",
        json={"seva_ids": [seva1.id, seva2.id], "end_date": "2026-02-15"},
    )
    assert resp.status_code == 200, resp.text
    assert all(row["status"] == "CLOSED" and row["end_date"] == "2026-02-15" for row in resp.json())
    assert _audit_count(session, "seva.update") >= 2


def test_bulk_finish_rolls_back_when_one_missing(authz_client, session: Session) -> None:
    _centre, user, event, leaf, good1, _good2, _inactive = _bulk_seed(session)
    authz_client.set_user(user)
    seva1 = _make_active_seva(session, good1.id, event.id, leaf.id)

    resp = authz_client.post(
        f"{API}/bulk-finish",
        json={"seva_ids": [seva1.id, "missing-seva-id"], "end_date": "2026-02-15"},
    )
    assert resp.status_code == 404, resp.text
    assert "missing-seva-id" in resp.json()["detail"]
    session.refresh(seva1)
    assert seva1.status is SevaStatus.ACTIVE
    assert seva1.end_date is None
    assert _audit_count(session, "seva.update") == 0
