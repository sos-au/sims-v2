"""Tour-planner allocation-gap projection over saved EOI placements."""

from __future__ import annotations

import csv
import io
import json
from datetime import date
from types import SimpleNamespace

import pytest
from sqlmodel import Session, select

from app.core.time import utc_now_naive
from app.models.audit_log import AuditLog
from app.models.role_enum import Role
from app.models.seva import SevaStatus
from app.models.seva_area import MASTER_TOUR_EVENT_TYPE_CODE, Event, EventType, SevaArea
from app.models.seva_demand import SevaDemand
from app.models.tour_allocation import TourAllocation, TourEventSevaDay
from app.models.user import Permission, RolePermission, UserCentreRole
from app.models.user import Role as RoleModel
from app.tests.test_allocation_report import (
    _add_demand,
    _add_seva,
    _assign,
    _make_centre,
    _make_sevadar,
    _make_user,
    _world,
)

API = "/api/v1/reports/allocation"
EXPORT = f"{API}/export"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _tour_world(session: Session, suffix: str) -> SimpleNamespace:
    centre = _make_centre(session, f"T{suffix}", f"Tour Centre {suffix}")
    event_type = EventType(code=MASTER_TOUR_EVENT_TYPE_CODE, name="Master Tour")
    category = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event_type.id,
        name=f"Tour Category {suffix}",
        code=f"TOUR.CAT.{suffix}",
        depth=0,
    )
    area = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event_type.id,
        parent_id=category.id,
        name=f"Tour Area {suffix}",
        code=f"TOUR.AREA.{suffix}",
        depth=1,
    )
    leaf_a = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event_type.id,
        parent_id=area.id,
        name=f"Tour Leaf {suffix} A",
        code=f"TOUR.LEAF.{suffix}.A",
        depth=2,
    )
    leaf_b = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event_type.id,
        parent_id=area.id,
        name=f"Tour Leaf {suffix} B",
        code=f"TOUR.LEAF.{suffix}.B",
        depth=2,
    )
    session.add_all([event_type, category, area, leaf_a, leaf_b])
    session.commit()
    event = Event(
        centre_id=centre.id,
        event_type_id=event_type.id,
        name=f"Master Tour {suffix}",
        is_active=True,
    )
    session.add(event)
    session.commit()

    planner = _make_user(session, f"tour-planner-{suffix.lower()}@sims.org.au")
    _assign(session, planner, Role.NATIONAL_ADMIN)
    centre_admin = _make_user(session, f"centre-admin-{suffix.lower()}@sims.org.au")
    _assign(session, centre_admin, Role.CENTRE_ADMIN, centre_id=centre.id)
    demand_a = _add_demand(
        session,
        event_id=event.id,
        seva_area_id=leaf_a.id,
        required_count=3,
        actor_id=planner.id,
    )
    demand_b = _add_demand(
        session,
        event_id=event.id,
        seva_area_id=leaf_b.id,
        required_count=2,
        actor_id=planner.id,
    )
    return SimpleNamespace(
        centre=centre,
        event_type=event_type,
        event=event,
        planner=planner,
        centre_admin=centre_admin,
        leaf_a=leaf_a,
        leaf_b=leaf_b,
        demand_a=demand_a,
        demand_b=demand_b,
    )


def _placement(
    session: Session,
    world: SimpleNamespace,
    *,
    target: SevaDemand,
    submission: str,
    sevadar_id: str | None = None,
    event_id: str | None = None,
) -> TourAllocation:
    row = TourAllocation(
        event_id=event_id or world.event.id,
        target_id=target.id,
        sevadar_id=sevadar_id,
        person_pinned=sevadar_id is not None,
        source_centre_id=world.centre.id,
        submission_id=submission,
        created_by=world.planner.id,
        updated_by=world.planner.id,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def _report(authz_client, user, event_id: str) -> dict:
    authz_client.set_user(user)
    response = authz_client.get(API, params={"event_id": event_id})
    assert response.status_code == 200, response.text
    return response.json()


def _rows_by_area(body: dict) -> dict[str, dict]:
    return {row["seva_area_id"]: row for row in body["rows"]}


def _summary(body: dict) -> tuple[int, int, int, str]:
    value = body["summary"]
    return (
        value["required_count"],
        value["allocated"],
        value["variance"],
        value["status"],
    )


def test_published_days_count_people_once_without_exposing_unpublished_drafts(
    authz_client, session: Session
) -> None:
    world = _tour_world(session, "DAYS")
    member = _make_sevadar(session, world.centre.id, "Local")
    other = _make_centre(session, "VIS", "Visiting Centre")
    visitor = _make_sevadar(session, other.id, "Visitor")
    member_seva = _add_seva(
        session, sevadar_id=member.id, event_id=world.event.id, seva_area_id=world.leaf_a.id
    )
    for submission in ("linked", "guest", "visitor", "not-published"):
        _placement(session, world, target=world.demand_a, submission=submission)
    for day in (1, 2):
        for submission, person, seva_id in (
            ("linked", member.id, member_seva.id),
            ("guest", None, None),
            ("visitor", visitor.id if day == 2 else None, None),
        ):
            session.add(
                TourEventSevaDay(
                    event_id=world.event.id,
                    seva_area_id=world.leaf_a.id,
                    area_label="Seva",
                    allocation_id=f"plan-{submission}",
                    submission_id=submission,
                    source_location_slug="melbourne",
                    service_date=date(2027, 5, day),
                    display_name=submission,
                    sevadar_id=person,
                    seva_id=seva_id,
                )
            )
    session.commit()
    regular = _rows_by_area(_report(authz_client, world.centre_admin, world.event.id))
    planner = _rows_by_area(_report(authz_client, world.planner, world.event.id))
    assert (regular[world.leaf_a.id]["allocated"], regular[world.leaf_b.id]["allocated"]) == (3, 0)
    assert (planner[world.leaf_a.id]["allocated"], planner[world.leaf_b.id]["allocated"]) == (4, 0)
    authz_client.set_user(world.centre_admin)
    detail = authz_client.get(f"{API}/demands/{world.demand_a.id}/people").json()
    # Only their own profile is visible: the two-day guest and visitor are
    # each counted once, and no draft-only applicant is included.
    assert detail == {
        "allocation_source": "operational_seva",
        "people": [
            {"display_name": "Local Kaur", "centre_name": world.centre.name, "role": "SEVADAR"}
        ],
        "restricted_count": 2,
    }
    # After a local profile is linked, an earlier unlinked day is still a
    # genuine event-only place if all ordinary assignments are later closed.
    session.add(
        TourEventSevaDay(
            event_id=world.event.id,
            seva_area_id=world.leaf_a.id,
            area_label="Seva",
            allocation_id="plan-linked",
            submission_id="linked",
            source_location_slug="melbourne",
            service_date=date(2027, 4, 30),
            display_name="linked",
        )
    )
    member_seva.status = SevaStatus.CLOSED
    session.add(member_seva)
    session.commit()
    assert (
        _rows_by_area(_report(authz_client, world.centre_admin, world.event.id))[world.leaf_a.id][
            "allocated"
        ]
        == 3
    )


def test_tour_planner_add_move_remove_drives_exact_demand_and_summary(
    authz_client, session: Session
) -> None:
    world = _tour_world(session, "FLOW")
    operational = _make_sevadar(session, world.centre.id, "Operational")
    # Existing operational Seva is deliberately ignored for a planner projection,
    # including when the saved-placement count is exactly zero.
    _add_seva(
        session,
        sevadar_id=operational.id,
        event_id=world.event.id,
        seva_area_id=world.leaf_a.id,
    )

    initial = _report(authz_client, world.planner, world.event.id)
    initial_a = _rows_by_area(initial)[world.leaf_a.id]
    assert initial_a["demand_id"] == world.demand_a.id
    assert initial_a["allocated"] == 0
    assert initial_a["allocation_source"] == "tour_planner"
    assert (initial_a["variance"], initial_a["status"]) == (-3, "Short (3)")
    assert _summary(initial) == (5, 0, -5, "Short (5)")

    guest = _placement(
        session,
        world,
        target=world.demand_a,
        submission="guest-flow",
    )
    matched = _placement(
        session,
        world,
        target=world.demand_a,
        submission="matched-flow",
        sevadar_id=_make_sevadar(session, world.centre.id, "Matched").id,
    )
    after_add = _report(authz_client, world.planner, world.event.id)
    assert _rows_by_area(after_add)[world.leaf_a.id]["allocated"] == 2
    assert _summary(after_add) == (5, 2, -3, "Short (3)")

    matched.target_id = world.demand_b.id
    session.add(matched)
    session.commit()
    after_move = _report(authz_client, world.planner, world.event.id)
    moved_rows = _rows_by_area(after_move)
    assert moved_rows[world.leaf_a.id]["allocated"] == 1
    assert moved_rows[world.leaf_b.id]["allocated"] == 1
    assert _summary(after_move) == (5, 2, -3, "Short (3)")

    session.delete(guest)
    session.commit()
    after_remove = _report(authz_client, world.planner, world.event.id)
    removed_rows = _rows_by_area(after_remove)
    assert removed_rows[world.leaf_a.id]["allocated"] == 0
    assert removed_rows[world.leaf_b.id]["allocated"] == 1
    assert _summary(after_remove) == (5, 1, -4, "Short (4)")


def test_tour_planner_counts_only_current_exact_demand_target_and_event(
    authz_client, session: Session
) -> None:
    world = _tour_world(session, "EXACT")
    _placement(
        session,
        world,
        target=world.demand_a,
        submission="retired-target-placement",
    )
    world.demand_a.deleted_at = utc_now_naive()
    session.add(world.demand_a)
    session.commit()
    replacement = _add_demand(
        session,
        event_id=world.event.id,
        seva_area_id=world.leaf_a.id,
        required_count=4,
        actor_id=world.planner.id,
    )
    _placement(session, world, target=replacement, submission="replacement-guest-one")
    _placement(session, world, target=replacement, submission="replacement-guest-two")
    other_event = Event(
        centre_id=world.centre.id,
        event_type_id=world.event_type.id,
        name="Another Master Tour",
    )
    session.add(other_event)
    session.commit()
    _placement(
        session,
        world,
        target=replacement,
        submission="wrong-event-placement",
        event_id=other_event.id,
    )

    body = _report(authz_client, world.planner, world.event.id)
    leaf_a_rows = [row for row in body["rows"] if row["seva_area_id"] == world.leaf_a.id]
    assert len(leaf_a_rows) == 1
    row = leaf_a_rows[0]
    assert row["demand_id"] == replacement.id
    assert row["required_count"] == 4
    assert row["allocated"] == 2
    assert row["allocation_source"] == "tour_planner"
    assert _summary(body) == (6, 2, -4, "Short (4)")


def test_master_tour_draft_visibility_requires_national_planner_authority(
    authz_client, session: Session
) -> None:
    world = _tour_world(session, "SCOPE")
    operational = _make_sevadar(session, world.centre.id, "Ordinary")
    _add_seva(
        session,
        sevadar_id=operational.id,
        event_id=world.event.id,
        seva_area_id=world.leaf_a.id,
    )
    # A duplicate operational row remains one distinct ordinary sevadar.
    _add_seva(
        session,
        sevadar_id=operational.id,
        event_id=world.event.id,
        seva_area_id=world.leaf_a.id,
    )
    _placement(session, world, target=world.demand_a, submission="scoped-guest-one")
    _placement(session, world, target=world.demand_a, submission="scoped-guest-two")
    other_host = _make_centre(session, "MEL", "Melbourne")
    _assign(session, world.centre_admin, Role.TOUR_COORDINATOR, centre_id=other_host.id)

    centre_view = _rows_by_area(_report(authz_client, world.centre_admin, world.event.id))[
        world.leaf_a.id
    ]
    assert centre_view["allocated"] == 1
    assert centre_view["allocation_source"] == "operational_seva"

    planner_view = _rows_by_area(_report(authz_client, world.planner, world.event.id))[
        world.leaf_a.id
    ]
    assert planner_view["allocated"] == 2
    assert planner_view["allocation_source"] == "tour_planner"


TOUR_COMMITTEE_PERMISSIONS = (
    "tour_eoi.read",
    "tour_eoi.allocate",
    "tour.manage",
    "reports.allocation.read",
)


def _assign_national_custom(session: Session, user, permission_codes: tuple[str, ...]) -> None:
    role = RoleModel(
        name=f"CUSTOM_{user.username.upper()}",
        label=f"Tour Committee {user.username}",
        label_key=f"tour committee {user.username}".casefold(),
        description="Test custom national role.",
        is_system=False,
        is_national=True,
    )
    session.add(role)
    session.flush()
    for code in permission_codes:
        permission = session.exec(select(Permission).where(Permission.code == code)).one()
        session.add(RolePermission(role_id=role.id, permission_id=permission.id))
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=None))
    session.commit()


def test_custom_national_role_with_tour_permissions_sees_planned_counts_and_people(
    authz_client, session: Session
) -> None:
    world = _tour_world(session, "COMMITTEE")
    _placement(session, world, target=world.demand_a, submission="committee-guest-one")
    _placement(session, world, target=world.demand_a, submission="committee-guest-two")
    committee = _make_user(session, "tour-committee@sims.org.au")
    _assign_national_custom(session, committee, TOUR_COMMITTEE_PERMISSIONS)

    row = _rows_by_area(_report(authz_client, committee, world.event.id))[world.leaf_a.id]
    assert row["allocated"] == 2
    assert row["allocation_source"] == "tour_planner"
    assert row["can_view_people"] is True
    detail = authz_client.get(f"{API}/demands/{world.demand_a.id}/people").json()
    assert detail["allocation_source"] == "tour_planner"
    planner_detail = _report(authz_client, world.planner, world.event.id)
    assert _rows_by_area(planner_detail)[world.leaf_a.id]["allocated"] == 2
    authz_client.set_user(world.planner)
    assert authz_client.get(f"{API}/demands/{world.demand_a.id}/people").json() == detail


@pytest.mark.parametrize(
    ("missing", "suffix"),
    [("tour_eoi.read", "NOREAD"), ("tour_eoi.allocate", "NOALLOC"), ("tour.manage", "NOMANAGE")],
)
def test_custom_national_role_without_every_planning_permission_sees_operational_counts(
    authz_client, session: Session, missing: str, suffix: str
) -> None:
    world = _tour_world(session, suffix)
    _placement(session, world, target=world.demand_a, submission="partial-guest")
    viewer = _make_user(session, f"partial-{suffix.lower()}@sims.org.au")
    _assign_national_custom(
        session, viewer, tuple(code for code in TOUR_COMMITTEE_PERMISSIONS if code != missing)
    )

    row = _rows_by_area(_report(authz_client, viewer, world.event.id))[world.leaf_a.id]
    assert row["allocated"] == 0
    assert row["allocation_source"] == "operational_seva"


def test_national_tour_planner_still_gets_distinct_operational_count_for_ordinary_event(
    authz_client, session: Session
) -> None:
    centre, _event_type, _category, _area, leaf, event, demand_owner = _world(session, "NORMAL")
    demand = _add_demand(
        session,
        event_id=event.id,
        seva_area_id=leaf.id,
        required_count=4,
        actor_id=demand_owner.id,
    )
    operational = _make_sevadar(session, centre.id, "Normal Ordinary")
    _add_seva(
        session,
        sevadar_id=operational.id,
        event_id=event.id,
        seva_area_id=leaf.id,
    )
    _add_seva(
        session,
        sevadar_id=operational.id,
        event_id=event.id,
        seva_area_id=leaf.id,
    )
    planner = _make_user(session, "normal-event-national-planner@sims.org.au")
    _assign(session, planner, Role.NATIONAL_ADMIN)
    fixture = SimpleNamespace(event=event, centre=centre, planner=planner)
    _placement(session, fixture, target=demand, submission="ignored-normal-draft-one")
    _placement(session, fixture, target=demand, submission="ignored-normal-draft-two")

    row = _rows_by_area(_report(authz_client, planner, event.id))[leaf.id]
    assert row["allocated"] == 1
    assert row["allocation_source"] == "operational_seva"


@pytest.mark.parametrize(
    ("user_attr", "expected_allocated", "expected_source"),
    [
        ("centre_admin", 1, "Operational seva"),
        ("planner", 2, "Tour planner"),
    ],
)
def test_export_uses_actor_scope_and_labels_allocation_source(
    authz_client,
    session: Session,
    user_attr: str,
    expected_allocated: int,
    expected_source: str,
) -> None:
    world = _tour_world(session, "EXPC" if user_attr == "centre_admin" else "EXPP")
    operational = _make_sevadar(session, world.centre.id, "Export Ordinary")
    _add_seva(
        session,
        sevadar_id=operational.id,
        event_id=world.event.id,
        seva_area_id=world.leaf_a.id,
    )
    _placement(session, world, target=world.demand_a, submission="export-guest-one")
    _placement(session, world, target=world.demand_a, submission="export-guest-two")

    user = getattr(world, user_attr)
    if user_attr == "centre_admin":
        # Planning access at another host must not widen the export permission.
        other_host = _make_centre(session, "MEL", "Melbourne")
        _assign(session, user, Role.TOUR_COORDINATOR, centre_id=other_host.id)
    authz_client.set_user(user)
    response = authz_client.get(
        EXPORT,
        params={"centre_id": world.centre.id, "event_id": world.event.id},
    )
    assert response.status_code == 200, response.text
    csv_rows = list(csv.reader(io.StringIO(response.content.decode("utf-8"))))
    header = next(row for row in csv_rows if row and row[0] == "Event")
    assert header[-1] == "Allocation source"
    row = next(row for row in csv_rows if row and row[0] == world.event.name)
    assert int(row[6]) == expected_allocated
    assert row[-1] == expected_source
    total = next(row for row in csv_rows if len(row) > 1 and row[1] == "Total")
    assert total[-1] == ""

    scope = json.loads(response.headers["X-Filter-Scope"])
    assert scope["centres"] == [world.centre.name]
    assert scope["event"] == world.event.name
    audits = session.exec(
        select(AuditLog).where(
            AuditLog.entity_type == "allocation_report_export",
            AuditLog.action == "reports.allocation.export",
            AuditLog.created_by == user.id,
        )
    ).all()
    assert len(audits) == 1
    assert json.loads(audits[0].old_value or "{}")["event"] == world.event.name
