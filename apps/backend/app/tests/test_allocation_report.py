"""Plan 25 Package 2 — allocation-gap report read model (Decision 029)."""

from __future__ import annotations

from datetime import datetime

import pytest
from sqlmodel import Session, select

from app.core.time import utc_now_naive
from app.models.centre import Centre, CentreHierarchyRole
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.seva import Seva, SevaRole, SevaStatus
from app.models.seva_area import Event, EventType, SevaArea
from app.models.seva_demand import SevaDemand
from app.models.sevadar import Sevadar
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole

API = "/api/v1/reports/allocation"
DEMAND_API = "/api/v1/seva-demand"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _make_user(session: Session, email: str) -> User:
    user = User(username=email.split("@", 1)[0], email=email)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _assign(session: Session, user: User, role: Role, *, centre_id: str | None = None) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).first()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def _make_centre(
    session: Session,
    code: str,
    name: str,
    *,
    hierarchy_role: CentreHierarchyRole = CentreHierarchyRole.PARENT,
    parent_centre_id: str | None = None,
) -> Centre:
    centre = Centre(
        name=name,
        code=code,
        hierarchy_role=hierarchy_role,
        parent_centre_id=parent_centre_id,
    )
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _taxonomy(
    session: Session, *, suffix: str, parent_centre_id: str
) -> tuple[EventType, SevaArea, SevaArea, SevaArea]:
    et = EventType(code=f"ET-{suffix}", name=f"Type {suffix}")
    category = SevaArea(
        parent_centre_id=parent_centre_id,
        event_type_id=et.id,
        name=f"Category {suffix}",
        code=f"CAT.{suffix}",
        depth=0,
    )
    area = SevaArea(
        parent_centre_id=parent_centre_id,
        event_type_id=et.id,
        parent_id=category.id,
        name=f"Area {suffix}",
        code=f"AREA.{suffix}",
        depth=1,
    )
    leaf = SevaArea(
        parent_centre_id=parent_centre_id,
        event_type_id=et.id,
        parent_id=area.id,
        name=f"Leaf {suffix}",
        code=f"LEAF.{suffix}",
        depth=2,
    )
    session.add(et)
    session.add(category)
    session.add(area)
    session.add(leaf)
    session.commit()
    session.refresh(et)
    session.refresh(category)
    session.refresh(area)
    session.refresh(leaf)
    return et, category, area, leaf


def _make_event(session: Session, *, centre_id: str, event_type_id: str, name: str) -> Event:
    event = Event(centre_id=centre_id, event_type_id=event_type_id, name=name, is_active=True)
    session.add(event)
    session.commit()
    session.refresh(event)
    return event


def _make_sevadar(session: Session, centre_id: str, name: str) -> Sevadar:
    sangat = Sangat(
        centre_id=centre_id, first_name=name, last_name="Kaur", gender=GenderEnum.FEMALE
    )
    session.add(sangat)
    session.commit()
    session.refresh(sangat)
    sevadar = Sevadar(sangat_id=sangat.id)
    session.add(sevadar)
    session.commit()
    session.refresh(sevadar)
    return sevadar


def _add_seva(
    session: Session,
    *,
    sevadar_id: str,
    event_id: str,
    seva_area_id: str,
    status: SevaStatus = SevaStatus.ACTIVE,
    deleted_at: datetime | None = None,
) -> Seva:
    row = Seva(
        sevadar_id=sevadar_id,
        event_id=event_id,
        seva_area_id=seva_area_id,
        role=SevaRole.SEVADAR,
        status=status,
        deleted_at=deleted_at,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def _add_demand(
    session: Session,
    *,
    event_id: str,
    seva_area_id: str,
    required_count: int,
    actor_id: str,
) -> SevaDemand:
    demand = SevaDemand(
        event_id=event_id,
        seva_area_id=seva_area_id,
        required_count=required_count,
        created_by=actor_id,
        updated_by=actor_id,
    )
    session.add(demand)
    session.commit()
    session.refresh(demand)
    return demand


def _world(session: Session, suffix: str = "A"):
    centre = _make_centre(session, f"C{suffix}", f"Centre {suffix}")
    et, category, area, leaf = _taxonomy(session, suffix=suffix, parent_centre_id=centre.id)
    event = _make_event(session, centre_id=centre.id, event_type_id=et.id, name=f"Event {suffix}")
    user = _make_user(session, email=f"admin{suffix.lower()}@sims.org.au")
    _assign(session, user, Role.CENTRE_ADMIN, centre_id=centre.id)
    return centre, et, category, area, leaf, event, user


def test_met_over_short_golden_and_summary(authz_client, session: Session) -> None:
    centre, _et, category, area, leaf, event, user = _world(session, "G")
    # Second leaf under same area for Over/Short mix
    leaf2 = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event.event_type_id,
        parent_id=area.id,
        name="Leaf G2",
        code="LEAF.G2",
        depth=2,
    )
    leaf3 = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event.event_type_id,
        parent_id=area.id,
        name="Leaf G3",
        code="LEAF.G3",
        depth=2,
    )
    session.add(leaf2)
    session.add(leaf3)
    session.commit()
    session.refresh(leaf2)
    session.refresh(leaf3)

    _add_demand(
        session, event_id=event.id, seva_area_id=leaf.id, required_count=2, actor_id=user.id
    )
    _add_demand(
        session, event_id=event.id, seva_area_id=leaf2.id, required_count=1, actor_id=user.id
    )
    _add_demand(
        session, event_id=event.id, seva_area_id=leaf3.id, required_count=3, actor_id=user.id
    )

    s1 = _make_sevadar(session, centre.id, "One")
    s2 = _make_sevadar(session, centre.id, "Two")
    s3 = _make_sevadar(session, centre.id, "Three")
    # Met: 2 ACTIVE on leaf
    _add_seva(session, sevadar_id=s1.id, event_id=event.id, seva_area_id=leaf.id)
    _add_seva(session, sevadar_id=s2.id, event_id=event.id, seva_area_id=leaf.id)
    # Over: 2 ACTIVE on leaf2 (required 1)
    _add_seva(session, sevadar_id=s1.id, event_id=event.id, seva_area_id=leaf2.id)
    _add_seva(session, sevadar_id=s3.id, event_id=event.id, seva_area_id=leaf2.id)
    # Short: 1 ACTIVE on leaf3 (required 3)
    _add_seva(session, sevadar_id=s2.id, event_id=event.id, seva_area_id=leaf3.id)

    authz_client.set_user(user)
    resp = authz_client.get(API)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    by_area = {row["seva_area_id"]: row for row in body["rows"]}
    assert by_area[leaf.id]["status"] == "Met"
    assert by_area[leaf.id]["allocated"] == 2
    assert by_area[leaf.id]["variance"] == 0
    assert by_area[leaf2.id]["status"] == "Over (+1)"
    assert by_area[leaf2.id]["allocated"] == 2
    assert by_area[leaf2.id]["variance"] == 1
    assert by_area[leaf3.id]["status"] == "Short (2)"
    assert by_area[leaf3.id]["allocated"] == 1
    assert by_area[leaf3.id]["variance"] == -2

    # Summary: required 2+1+3=6, allocated 2+2+1=5 → Short (1)
    assert body["summary"]["required_count"] == 6
    assert body["summary"]["allocated"] == 5
    assert body["summary"]["variance"] == -1
    assert body["summary"]["status"] == "Short (1)"
    assert body["summary"]["row_count"] == 3


def test_distinct_sevadar_and_inactive_soft_deleted_excluded(
    authz_client, session: Session
) -> None:
    centre, _et, _cat, _area, leaf, event, user = _world(session, "D")
    _add_demand(
        session, event_id=event.id, seva_area_id=leaf.id, required_count=10, actor_id=user.id
    )
    s1 = _make_sevadar(session, centre.id, "Dup")
    s2 = _make_sevadar(session, centre.id, "Other")
    # Same sevadar twice would be unusual but count distinct — only one row per sevadar
    _add_seva(session, sevadar_id=s1.id, event_id=event.id, seva_area_id=leaf.id)
    _add_seva(
        session, sevadar_id=s1.id, event_id=event.id, seva_area_id=leaf.id
    )  # duplicate ACTIVE
    _add_seva(
        session,
        sevadar_id=s2.id,
        event_id=event.id,
        seva_area_id=leaf.id,
        status=SevaStatus.INACTIVE,
    )
    _add_seva(
        session,
        sevadar_id=_make_sevadar(session, centre.id, "Closed").id,
        event_id=event.id,
        seva_area_id=leaf.id,
        status=SevaStatus.CLOSED,
    )
    _add_seva(
        session,
        sevadar_id=_make_sevadar(session, centre.id, "Deleted").id,
        event_id=event.id,
        seva_area_id=leaf.id,
        deleted_at=utc_now_naive(),
    )

    authz_client.set_user(user)
    body = authz_client.get(API).json()
    row = body["rows"][0]
    assert row["allocated"] == 1  # only distinct ACTIVE non-deleted s1
    assert row["allocation_source"] == "operational_seva"


def test_filters_apply_before_summary(authz_client, session: Session) -> None:
    centre, _et, category, area, leaf, event, user = _world(session, "F")
    et2, cat2, area2, leaf2 = _taxonomy(session, suffix="F2", parent_centre_id=centre.id)
    event2 = _make_event(session, centre_id=centre.id, event_type_id=et2.id, name="Event F2")
    _add_demand(
        session, event_id=event.id, seva_area_id=leaf.id, required_count=2, actor_id=user.id
    )
    _add_demand(
        session, event_id=event2.id, seva_area_id=leaf2.id, required_count=5, actor_id=user.id
    )
    s = _make_sevadar(session, centre.id, "Only")
    _add_seva(session, sevadar_id=s.id, event_id=event.id, seva_area_id=leaf.id)

    authz_client.set_user(user)
    filtered = authz_client.get(API, params={"event_id": event.id})
    assert filtered.status_code == 200
    body = filtered.json()
    assert body["summary"]["row_count"] == 1
    assert body["summary"]["required_count"] == 2
    assert body["summary"]["allocated"] == 1
    assert body["summary"]["status"] == "Short (1)"

    by_cat = authz_client.get(API, params={"category_id": category.id}).json()
    assert by_cat["summary"]["row_count"] == 1
    assert by_cat["rows"][0]["seva_area_id"] == leaf.id

    by_area = authz_client.get(API, params={"area_id": area.id}).json()
    assert by_area["summary"]["row_count"] == 1

    by_leaf = authz_client.get(API, params={"sub_area_id": leaf.id}).json()
    assert by_leaf["summary"]["row_count"] == 1
    assert by_leaf["summary"]["required_count"] == 2


def test_write_methods_rejected(authz_client, session: Session) -> None:
    _centre, _et, _cat, _area, _leaf, _event, user = _world(session, "W")
    authz_client.set_user(user)
    assert authz_client.post(API, json={}).status_code == 405
    assert authz_client.patch(API, json={}).status_code == 405
    assert authz_client.put(API, json={}).status_code == 405
    assert authz_client.delete(API).status_code == 405


def test_cross_centre_denial(authz_client, session: Session) -> None:
    centre_a, _et, _cat, _area, leaf_a, event_a, user_a = _world(session, "X")
    _centre_b, _etb, _catb, _areab, _leafb, _eventb, user_b = _world(session, "Y")
    _add_demand(
        session, event_id=event_a.id, seva_area_id=leaf_a.id, required_count=1, actor_id=user_a.id
    )

    authz_client.set_user(user_b)
    body = authz_client.get(API).json()
    assert all(row["centre_id"] != centre_a.id for row in body["rows"])
    assert body["summary"]["row_count"] == 0


def test_parent_inherits_satellite_rows(authz_client, session: Session) -> None:
    parent = _make_centre(session, "PAR2", "Parent 2")
    sat = _make_centre(
        session,
        "SAT2",
        "Sat 2",
        hierarchy_role=CentreHierarchyRole.SATELLITE,
        parent_centre_id=parent.id,
    )
    et, _cat, _area, leaf = _taxonomy(session, suffix="PS2", parent_centre_id=sat.id)
    event = _make_event(session, centre_id=sat.id, event_type_id=et.id, name="Sat Ev")
    sat_admin = _make_user(session, "sat2@sims.org.au")
    _assign(session, sat_admin, Role.CENTRE_ADMIN, centre_id=sat.id)
    parent_admin = _make_user(session, "par2@sims.org.au")
    _assign(session, parent_admin, Role.CENTRE_ADMIN, centre_id=parent.id)
    _add_demand(
        session, event_id=event.id, seva_area_id=leaf.id, required_count=4, actor_id=sat_admin.id
    )

    authz_client.set_user(parent_admin)
    body = authz_client.get(API).json()
    assert any(row["centre_id"] == sat.id for row in body["rows"])
    assert body["summary"]["required_count"] == 4


def test_soft_deleted_demand_excluded(authz_client, session: Session) -> None:
    _centre, _et, _cat, _area, leaf, event, user = _world(session, "SD")
    demand = _add_demand(
        session, event_id=event.id, seva_area_id=leaf.id, required_count=2, actor_id=user.id
    )
    authz_client.set_user(user)
    assert authz_client.delete(f"{DEMAND_API}/{demand.id}").status_code == 204
    body = authz_client.get(API).json()
    assert body["summary"]["row_count"] == 0
