"""Comms Management audience, list entry and preview HTTP API."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

import pytest
from fastapi import HTTPException
from sqlmodel import Session, select

from app.api.routes.comms import _claim_revision
from app.core.time import utc_now
from app.main import app
from app.models.audit_log import AuditLog
from app.models.centre import Centre, CentreHierarchyRole
from app.models.comms import CommsAudience, CommsListEntry
from app.models.role_enum import Role
from app.models.seva_area import SevaArea
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.tests.test_comms_selection_cohort import AS_OF, MONDAY, _World

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]

API = "/api/v1/comms"
STALE_MESSAGE = "This audience was changed by someone else. Reload and try again."


@pytest.fixture
def world(session: Session) -> _World:
    return _World(session)


def _grant(session: Session, user: User, role: Role, centre_id: str | None) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def _user(session: Session, role: Role, centre_id: str | None, label: str) -> User:
    user = User(username=f"comms-{label}", email=f"comms-{label}@example.test")
    session.add(user)
    session.commit()
    _grant(session, user, role, centre_id)
    session.refresh(user)
    return user


@pytest.fixture
def admin(session: Session, world: _World, authz_client: Any) -> User:
    user = _user(session, Role.CENTRE_ADMIN, world.centre.id, "admin")
    authz_client.set_user(user)
    return user


def _body(world: _World, **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "centre_id": world.centre.id,
        "name": "Pool list",
        "purpose": "PROPERTY_POOL_ACTIVE",
        "category_area_id": world.property.id,
        "team_area_id": world.pool.id,
    }
    body.update(overrides)
    return body


def _create(client: Any, world: _World, **overrides: Any) -> dict[str, Any]:
    response = client.post(f"{API}/audiences", json=_body(world, **overrides))
    assert response.status_code == 201, response.text
    created: dict[str, Any] = response.json()
    return created


_EDITABLE_KEYS = (
    "name",
    "purpose",
    "category_area_id",
    "team_area_id",
    "membership_mode",
    "sevadar_statuses",
    "member_statuses",
    "attendance_enabled",
    "attendance_threshold",
    "attendance_window_months",
    "day_rules",
    "ignored_area_ids",
    "group_size",
)


def _update_body(audience: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    body = {key: audience[key] for key in _EDITABLE_KEYS}
    body["expected_revision"] = audience["revision"]
    body.update(overrides)
    return body


def _entries_url(audience_id: str) -> str:
    return f"{API}/audiences/{audience_id}/entries"


def _add_entry(client: Any, audience_id: str, **fields: Any) -> Any:
    body = {"reason": "Test reason", **fields}
    return client.post(_entries_url(audience_id), json=body)


def _audit_rows(session: Session, action: str) -> list[AuditLog]:
    return list(session.exec(select(AuditLog).where(AuditLog.action == action)).all())


# ---------------------------------------------------------------------------
# Audiences
# ---------------------------------------------------------------------------


def test_create_read_update_round_trip(
    session: Session, world: _World, admin: User, authz_client: Any
) -> None:
    created = _create(authz_client, world)

    assert created["revision"] == 1
    assert created["ignored_area_ids"] == [world.register.id]
    assert [(rule["weekday"], rule["mode"]) for rule in created["day_rules"]] == [
        (6, "FULL_DAY"),
        (2, "FROM_TIME"),
    ]
    assert created["membership_mode"] == "ONLY_SELECTED_IN_CATEGORY"
    assert created["sevadar_statuses"] == ["Active"]
    assert created["member_statuses"] == ["ACTIVE"]
    assert authz_client.get(f"{API}/audiences/{created['id']}").json() == created
    listed = authz_client.get(f"{API}/audiences", params={"centre_id": world.centre.id}).json()
    assert [row["id"] for row in listed] == [created["id"]]

    response = authz_client.put(
        f"{API}/audiences/{created['id']}",
        json=_update_body(created, name="Pool list renamed", attendance_threshold=3),
    )

    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["revision"] == 2
    assert updated["name"] == "Pool list renamed"
    assert updated["attendance_threshold"] == 3
    assert authz_client.get(f"{API}/audiences/{created['id']}").json() == updated
    create_rows = _audit_rows(session, "comms.audience.create")
    assert [(row.entity_id, row.created_by) for row in create_rows] == [(created["id"], admin.id)]
    changed = {
        row.field: (row.old_value, row.new_value)
        for row in _audit_rows(session, "comms.audience.update")
    }
    assert changed == {
        "name": ("Pool list", "Pool list renamed"),
        "attendance_threshold": ("1", "3"),
    }


def test_explicit_ignored_areas_and_day_rules_are_stored(
    world: _World, admin: User, authz_client: Any
) -> None:
    rules = [{"weekday": 0, "mode": "FROM_TIME", "from_time": "09:30", "applies_to": "ALL"}]

    created = _create(
        authz_client, world, ignored_area_ids=[world.kitchen.id], day_rules=rules, group_size=40
    )

    assert created["ignored_area_ids"] == [world.kitchen.id]
    assert created["day_rules"] == rules
    assert created["group_size"] == 40


def test_default_ignored_areas_match_register_name_in_any_case_and_skip_inactive(
    session: Session, world: _World, admin: User, authz_client: Any
) -> None:
    world.register.name = "ATTENDANCE register"
    inactive = SevaArea(
        parent_centre_id=world.centre.id,
        parent_id=world.admin.id,
        event_type_id=world.event_type.id,
        name="Attendance Register",
        code="ADMIN.REG2",
        depth=1,
        is_active=False,
    )
    session.add_all([world.register, inactive])
    session.commit()

    created = _create(authz_client, world)

    assert created["ignored_area_ids"] == [world.register.id]


def test_stale_revision_conflict(world: _World, admin: User, authz_client: Any) -> None:
    created = _create(authz_client, world)
    url = f"{API}/audiences/{created['id']}"
    assert authz_client.put(url, json=_update_body(created, group_size=60)).status_code == 200

    response = authz_client.put(url, json=_update_body(created, group_size=70))

    assert response.status_code == 409
    assert response.json()["detail"] == STALE_MESSAGE
    assert authz_client.get(url).json()["group_size"] == 60


def test_update_keeps_stored_day_rules_and_ignored_areas_when_omitted(
    session: Session, world: _World, admin: User, authz_client: Any
) -> None:
    rules = [{"weekday": 0, "mode": "FROM_TIME", "from_time": "09:30", "applies_to": "ALL"}]
    created = _create(authz_client, world, ignored_area_ids=[world.kitchen.id], day_rules=rules)
    body = _update_body(created, name="Renamed list")
    del body["day_rules"], body["ignored_area_ids"]

    response = authz_client.put(f"{API}/audiences/{created['id']}", json=body)

    assert response.status_code == 200, response.text
    assert response.json()["day_rules"] == rules
    assert response.json()["ignored_area_ids"] == [world.kitchen.id]
    fields = {row.field for row in _audit_rows(session, "comms.audience.update")}
    assert fields == {"name"}


_SERVER_SET = {"revision", "updated_at"}


def test_name_only_update_keeps_every_other_field(
    session: Session, world: _World, admin: User, authz_client: Any
) -> None:
    rules = [{"weekday": 0, "mode": "FROM_TIME", "from_time": "09:30", "applies_to": "ALL"}]
    created = _create(
        authz_client,
        world,
        membership_mode="ANY_SELECTED",
        sevadar_statuses=["Active", "On Break"],
        member_statuses=["ACTIVE", "OPTOUT"],
        attendance_enabled=False,
        attendance_threshold=3,
        attendance_window_months=12,
        day_rules=rules,
        ignored_area_ids=[world.kitchen.id],
        group_size=40,
    )

    response = authz_client.put(
        f"{API}/audiences/{created['id']}",
        json={"name": "Renamed list", "expected_revision": created["revision"]},
    )

    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["name"] == "Renamed list"
    kept = {key: value for key, value in created.items() if key not in _SERVER_SET | {"name"}}
    assert {key: updated[key] for key in kept} == kept
    fields = {row.field for row in _audit_rows(session, "comms.audience.update")}
    assert fields == {"name"}


def test_update_with_only_a_new_threshold_changes_only_the_threshold(
    session: Session, world: _World, admin: User, authz_client: Any
) -> None:
    created = _create(authz_client, world, membership_mode="ANY_SELECTED", group_size=40)

    response = authz_client.put(
        f"{API}/audiences/{created['id']}",
        json={"attendance_threshold": 5, "expected_revision": created["revision"]},
    )

    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["attendance_threshold"] == 5
    kept = {
        key: value
        for key, value in created.items()
        if key not in _SERVER_SET | {"attendance_threshold"}
    }
    assert {key: updated[key] for key in kept} == kept
    fields = {row.field for row in _audit_rows(session, "comms.audience.update")}
    assert fields == {"attendance_threshold"}


def test_update_rejects_an_invalid_merged_audience(
    session: Session, world: _World, admin: User, authz_client: Any
) -> None:
    created = _create(authz_client, world)
    url = f"{API}/audiences/{created['id']}"
    revision = {"expected_revision": created["revision"]}

    team_outside_category = authz_client.put(
        url, json={"team_area_id": world.ushering.id, **revision}
    )
    null_name = authz_client.put(url, json={"name": None, **revision})
    stored = session.get(CommsAudience, created["id"])
    assert stored is not None
    stored.attendance_threshold = 0
    session.add(stored)
    session.commit()
    stored_out_of_bounds = authz_client.put(url, json={"name": "Renamed", **revision})

    assert team_outside_category.status_code == 422
    assert "inside" in team_outside_category.json()["detail"]
    assert null_name.status_code == 422
    assert stored_out_of_bounds.status_code == 422
    session.refresh(stored)
    assert (stored.revision, stored.name) == (1, "Pool list")


def test_update_contract_marks_every_editable_field_optional() -> None:
    schema = app.openapi()["components"]["schemas"]["CommsAudienceUpdate"]

    assert schema["required"] == ["expected_revision"]
    assert set(schema["properties"]) == {*_EDITABLE_KEYS, "expected_revision"}
    assert schema["properties"]["name"]["type"] == "string"
    assert schema["properties"]["attendance_threshold"]["maximum"] == 366


def test_revision_claim_lets_only_one_save_win(
    session: Session, world: _World, admin: User
) -> None:
    audience = world.audience()

    _claim_revision(session, audience.id, 1, admin.id)

    with pytest.raises(HTTPException) as lost:
        _claim_revision(session, audience.id, 1, admin.id)
    assert lost.value.status_code == 409
    assert lost.value.detail == STALE_MESSAGE
    session.refresh(audience)
    assert audience.revision == 2


def test_duplicate_audience_name_conflicts(world: _World, admin: User, authz_client: Any) -> None:
    _create(authz_client, world)

    response = authz_client.post(f"{API}/audiences", json=_body(world))

    assert response.status_code == 409


def _duplicate_weekday(world: _World) -> dict[str, Any]:
    rule = {"weekday": 1, "mode": "FULL_DAY", "applies_to": "ALL"}
    return {"day_rules": [rule, rule]}


def _from_time_without_time(world: _World) -> dict[str, Any]:
    rule = {"weekday": 1, "mode": "FROM_TIME", "applies_to": "ALL"}
    return {"day_rules": [rule]}


VALIDATION_CASES: dict[str, Callable[[_World], dict[str, Any]]] = {
    "team_outside_category": lambda w: {"team_area_id": w.ushering.id},
    "duplicate_weekday": _duplicate_weekday,
    "from_time_without_time": _from_time_without_time,
    "threshold_zero": lambda w: {"attendance_threshold": 0},
    "unknown_team_area": lambda w: {"team_area_id": "missing-area"},
    "unknown_category_area": lambda w: {"category_area_id": "missing-area"},
    "unknown_ignored_area": lambda w: {"ignored_area_ids": ["missing-area"]},
}


@pytest.mark.parametrize("case", sorted(VALIDATION_CASES))
def test_validation_rejects(world: _World, admin: User, authz_client: Any, case: str) -> None:
    overrides = VALIDATION_CASES[case](world)

    created = authz_client.post(f"{API}/audiences", json=_body(world, **overrides))
    valid = _create(authz_client, world, name="Valid list")
    updated = authz_client.put(
        f"{API}/audiences/{valid['id']}", json=_update_body(valid, **overrides)
    )

    assert created.status_code == 422
    assert updated.status_code == 422


def test_team_area_may_be_the_category_itself(
    world: _World, admin: User, authz_client: Any
) -> None:
    created = _create(authz_client, world, team_area_id=world.property.id)

    assert created["team_area_id"] == world.property.id


def test_inactive_area_rejected(
    session: Session, world: _World, admin: User, authz_client: Any
) -> None:
    world.pool.is_active = False
    session.add(world.pool)
    session.commit()

    response = authz_client.post(f"{API}/audiences", json=_body(world))

    assert response.status_code == 422
    assert "not active" in response.json()["detail"]


def test_area_from_another_catalogue_rejected(
    session: Session, world: _World, admin: User, authz_client: Any
) -> None:
    other = world.other_centre()
    foreign = SevaArea(
        parent_centre_id=other.id,
        event_type_id=world.event_type.id,
        name="Foreign Pool",
        code="FOREIGN.POOL",
        depth=0,
    )
    session.add(foreign)
    session.commit()

    response = authz_client.post(
        f"{API}/audiences", json=_body(world, category_area_id=foreign.id, team_area_id=foreign.id)
    )

    assert response.status_code == 422
    assert "catalogue" in response.json()["detail"]


def test_satellite_centre_uses_its_parent_catalogue(
    session: Session, world: _World, authz_client: Any
) -> None:
    satellite = Centre(
        name="Test Centre Satellite",
        code="TCS",
        state="VIC",
        hierarchy_role=CentreHierarchyRole.SATELLITE,
        parent_centre_id=world.centre.id,
    )
    session.add(satellite)
    session.commit()
    authz_client.set_user(_user(session, Role.CENTRE_ADMIN, satellite.id, "satellite"))

    created = authz_client.post(f"{API}/audiences", json=_body(world, centre_id=satellite.id))

    assert created.status_code == 201, created.text
    assert created.json()["ignored_area_ids"] == [world.register.id]
    own_area = SevaArea(
        parent_centre_id=satellite.id,
        event_type_id=world.event_type.id,
        name="Satellite Own",
        code="SAT.OWN",
        depth=0,
    )
    session.add(own_area)
    session.commit()
    rejected = authz_client.post(
        f"{API}/audiences",
        json=_body(
            world,
            centre_id=satellite.id,
            name="Own area list",
            category_area_id=own_area.id,
            team_area_id=own_area.id,
        ),
    )
    assert rejected.status_code == 422


def test_unknown_audience_is_404(world: _World, admin: User, authz_client: Any) -> None:
    assert authz_client.get(f"{API}/audiences/missing").status_code == 404
    assert authz_client.post(f"{API}/audiences/missing/preview", json={}).status_code == 404
    assert authz_client.get(_entries_url("missing")).status_code == 404


# ---------------------------------------------------------------------------
# Permissions and scope
# ---------------------------------------------------------------------------


def test_other_centre_forbidden(
    session: Session, world: _World, admin: User, authz_client: Any
) -> None:
    audience = _create(authz_client, world)
    other = world.other_centre()
    authz_client.set_user(_user(session, Role.CENTRE_ADMIN, other.id, "other-admin"))
    base = f"{API}/audiences/{audience['id']}"

    assert authz_client.get(base).status_code == 403
    assert authz_client.put(base, json=_update_body(audience)).status_code == 403
    assert authz_client.get(f"{base}/entries").status_code == 403
    assert _add_entry(authz_client, audience["id"], **_number("INCLUDE")).status_code == 403
    assert authz_client.post(f"{base}/preview", json={}).status_code == 403
    assert (
        authz_client.post(f"{API}/audiences", json=_body(world, name="Elsewhere")).status_code
        == 403
    )
    assert (
        authz_client.get(f"{API}/audiences", params={"centre_id": world.centre.id}).status_code
        == 403
    )
    assert authz_client.get(f"{API}/audiences").json() == []


def test_viewer_denied_read(session: Session, world: _World, authz_client: Any) -> None:
    viewer = _user(session, Role.VIEWER, world.centre.id, "viewer")
    audience = world.audience()
    authz_client.set_user(viewer)

    assert authz_client.get(f"{API}/audiences").status_code == 403
    assert authz_client.get(f"{API}/audiences/{audience.id}").status_code == 403
    assert authz_client.post(f"{API}/audiences/{audience.id}/preview", json={}).status_code == 403
    assert authz_client.post(f"{API}/audiences", json=_body(world)).status_code == 403


def test_coordinator_allowed(session: Session, world: _World, authz_client: Any) -> None:
    authz_client.set_user(_user(session, Role.COORDINATOR, world.centre.id, "coordinator"))

    created = _create(authz_client, world)

    assert authz_client.get(f"{API}/audiences/{created['id']}").status_code == 200
    assert authz_client.get(f"{API}/audiences").status_code == 200
    assert _add_entry(authz_client, created["id"], **_number("EXCLUDE")).status_code == 201
    assert authz_client.post(f"{API}/audiences/{created['id']}/preview", json={}).status_code == 200


# ---------------------------------------------------------------------------
# List entries
# ---------------------------------------------------------------------------


def _number(list_kind: str, phone: str = "0412 000 111") -> dict[str, Any]:
    return {"list_kind": list_kind, "target_kind": "NUMBER", "phone": phone}


def _sevadar_target(list_kind: str, sevadar_id: str) -> dict[str, Any]:
    return {"list_kind": list_kind, "target_kind": "SEVADAR", "sevadar_id": sevadar_id}


def test_entry_add_duplicate_remove_with_audit(
    session: Session, world: _World, admin: User, authz_client: Any
) -> None:
    audience = _create(authz_client, world)
    sevadar = world.sevadar("Entry Target", world.pool)

    added = _add_entry(authz_client, audience["id"], **_number("EXCLUDE"))
    duplicate = _add_entry(authz_client, audience["id"], **_number("EXCLUDE", "+61 412 000 111"))
    by_sevadar = _add_entry(authz_client, audience["id"], **_sevadar_target("INCLUDE", sevadar.id))

    assert added.status_code == 201, added.text
    assert added.json()["phone_e164"] == "+61412000111"
    assert added.json()["created_by"] == admin.id
    assert duplicate.status_code == 409
    assert by_sevadar.status_code == 201, by_sevadar.text
    exclusions = authz_client.get(_entries_url(audience["id"]), params={"list_kind": "EXCLUDE"})
    assert [row["id"] for row in exclusions.json()] == [added.json()["id"]]
    assert len(authz_client.get(_entries_url(audience["id"])).json()) == 2

    removed = authz_client.delete(f"{_entries_url(audience['id'])}/{added.json()['id']}")

    assert removed.status_code == 204
    stored = session.get(CommsListEntry, added.json()["id"])
    assert stored is not None
    session.refresh(stored)
    assert (stored.removed_by, stored.active_key) == (admin.id, None)
    assert stored.removed_at is not None
    again = authz_client.delete(f"{_entries_url(audience['id'])}/{added.json()['id']}")
    assert again.status_code == 404
    listed = authz_client.get(_entries_url(audience["id"]), params={"list_kind": "EXCLUDE"})
    assert listed.json() == []
    readded = _add_entry(authz_client, audience["id"], **_number("EXCLUDE"))
    assert readded.status_code == 201

    add_rows = _audit_rows(session, "comms.list_entry.add")
    remove_rows = _audit_rows(session, "comms.list_entry.remove")
    assert len(add_rows) == 3
    assert len(remove_rows) == 1
    assert remove_rows[0].entity_id == added.json()["id"]
    sevadar_row = next(row for row in add_rows if row.entity_id == by_sevadar.json()["id"])
    assert sevadar.id in (sevadar_row.new_value or "")
    assert "SEVADAR" in (sevadar_row.new_value or "")
    assert "INCLUDE" in (sevadar_row.new_value or "")
    for row in [*add_rows, *remove_rows]:
        assert row.created_by == admin.id
        assert row.centre_id == world.centre.id
        stored_text = " ".join(str(part) for part in (row.old_value, row.new_value, row.reason))
        assert "412000111" not in stored_text
        assert "412 000 111" not in stored_text
        assert "Test reason" not in stored_text


@pytest.mark.parametrize("list_kind", ["EXCLUDE", "INCLUDE"])
@pytest.mark.parametrize(
    ("phone", "problem"),
    [
        ("03 9000 0001", "landline"),
        ("0411 111 111", "dummy"),
        ("12345", "not a valid"),
        ("   ", "Enter a"),
    ],
)
def test_entry_rejects_landline_and_dummy(
    world: _World, admin: User, authz_client: Any, list_kind: str, phone: str, problem: str
) -> None:
    audience = _create(authz_client, world)

    response = _add_entry(authz_client, audience["id"], **_number(list_kind, phone))

    assert response.status_code == 422
    assert problem in response.json()["detail"]
    assert phone.strip() not in response.json()["detail"] or not phone.strip()


def test_entry_accepts_international_mobile_on_both_lists(
    world: _World, admin: User, authz_client: Any
) -> None:
    audience = _create(authz_client, world)

    first = _add_entry(authz_client, audience["id"], **_number("EXCLUDE", "+64 21 123 4567"))
    second = _add_entry(authz_client, audience["id"], **_number("INCLUDE", "+44 7700 900123"))

    assert first.status_code == 201
    assert first.json()["phone_e164"] == "+64211234567"
    assert second.status_code == 201


def test_entry_rejects_target_on_other_list(world: _World, admin: User, authz_client: Any) -> None:
    audience = _create(authz_client, world)
    sevadar = world.sevadar("Other List Target", world.pool)
    assert _add_entry(authz_client, audience["id"], **_number("EXCLUDE")).status_code == 201
    assert (
        _add_entry(
            authz_client, audience["id"], **_sevadar_target("EXCLUDE", sevadar.id)
        ).status_code
        == 201
    )

    number = _add_entry(authz_client, audience["id"], **_number("INCLUDE", "0412000111"))
    person = _add_entry(authz_client, audience["id"], **_sevadar_target("INCLUDE", sevadar.id))

    assert number.status_code == 409
    assert person.status_code == 409
    assert "other list" in number.json()["detail"]


def test_sevadar_entry_needs_sevadar_read_at_the_member_centre(
    session: Session, world: _World, admin: User, authz_client: Any
) -> None:
    audience = _create(authz_client, world)
    local = world.sevadar("Same Centre", world.pool)
    other = world.other_centre()
    elsewhere = world.sevadar("Other Centre", centre=other)

    def add(list_kind: str, sevadar_id: str) -> Any:
        return _add_entry(authz_client, audience["id"], **_sevadar_target(list_kind, sevadar_id))

    same_centre = add("INCLUDE", local.id)
    include_unscoped = add("INCLUDE", elsewhere.id)
    exclude_unscoped = add("EXCLUDE", elsewhere.id)
    unknown = add("INCLUDE", "no-such-id")
    _grant(session, admin, Role.VIEWER, other.id)
    include_scoped = add("INCLUDE", elsewhere.id)

    assert same_centre.status_code == 201, same_centre.text
    for hidden in (include_unscoped, exclude_unscoped, unknown):
        assert hidden.status_code == 422
        assert hidden.json() == {"detail": "Sevadar not found."}
    assert include_scoped.status_code == 201, include_scoped.text


def test_entry_body_must_match_target_kind(world: _World, admin: User, authz_client: Any) -> None:
    audience = _create(authz_client, world)

    wrong = _add_entry(
        authz_client, audience["id"], list_kind="EXCLUDE", target_kind="NUMBER", sevadar_id="x"
    )

    assert wrong.status_code == 422


def test_delete_entry_of_another_audience_is_404(
    world: _World, admin: User, authz_client: Any
) -> None:
    first = _create(authz_client, world)
    second = _create(authz_client, world, name="Second list")
    entry = _add_entry(authz_client, first["id"], **_number("EXCLUDE")).json()

    response = authz_client.delete(f"{_entries_url(second['id'])}/{entry['id']}")

    assert response.status_code == 404


# ---------------------------------------------------------------------------
# Preview
# ---------------------------------------------------------------------------


def test_preview_lists_numbers_names_and_reasons(
    world: _World, admin: User, authz_client: Any
) -> None:
    world.sevadar("Kept", world.pool, mobile="0412 000 101")
    world.sevadar("No Mobile", world.pool)
    excluded = world.sevadar("Excluded", world.pool, mobile="0412 000 103")
    world.sevadar("Landline", world.pool, mobile="03 9000 0004")
    world.sevadar("Kitchen Only", world.kitchen, mobile="0412 000 105")
    audience = _create(authz_client, world, attendance_enabled=False)
    assert (
        _add_entry(
            authz_client, audience["id"], **_sevadar_target("EXCLUDE", excluded.id)
        ).status_code
        == 201
    )
    assert (
        _add_entry(authz_client, audience["id"], **_number("INCLUDE", "0412 000 999")).status_code
        == 201
    )

    response = authz_client.post(
        f"{API}/audiences/{audience['id']}/preview", json={"as_of": AS_OF.isoformat()}
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["as_of"] == "2026-10-28"
    assert body["numbers"] == [
        {
            "order": 1,
            "e164": "+61412000101",
            "card_number": 101,
            "name": "Test Sevadar Kept",
            "source": "MOBILE",
        },
        {
            "order": 2,
            "e164": "+61412000999",
            "card_number": None,
            "name": None,
            "source": "INCLUDED_NUMBER",
        },
    ]
    assert body["outcomes"] == [
        {"card_number": 101, "name": "Test Sevadar Kept", "kept": True, "reason": "Kept"},
        {
            "card_number": 102,
            "name": "Test Sevadar No Mobile",
            "kept": False,
            "reason": "Mobile missing",
        },
        {
            "card_number": 103,
            "name": "Test Sevadar Excluded",
            "kept": False,
            "reason": "Sevadar excluded",
        },
        {
            "card_number": 104,
            "name": "Test Sevadar Landline",
            "kept": False,
            "reason": "Mobile is a landline",
        },
    ]
    assert body["action_needed"] == [
        {"card_number": 102, "name": "Test Sevadar No Mobile", "kind": "MISSING"},
        {"card_number": 104, "name": "Test Sevadar Landline", "kind": "AU_LANDLINE"},
    ]
    steps = {step["label"]: step["count"] for step in body["step_counts"]}
    assert body["step_counts"][0] == {"label": "Team membership", "count": 4}
    assert steps["Sevadar exclusions"] == 3
    assert steps["Unique numbers"] == 2
    assert body["untimed_attendance"] == []


def test_preview_outcomes_put_no_card_last_then_sort_by_name(
    session: Session, world: _World, admin: User, authz_client: Any
) -> None:
    world.sevadar("Carded", world.pool, mobile="0412 000 201")
    beta = world.sevadar("Beta", world.pool, mobile="0412 000 202")
    alpha = world.sevadar("Alpha", world.pool, mobile="0412 000 203")
    for sevadar in (beta, alpha):
        sevadar.simsv1_card_id = None
        session.add(sevadar)
    session.commit()
    audience = _create(authz_client, world, attendance_enabled=False)

    body = authz_client.post(f"{API}/audiences/{audience['id']}/preview", json={}).json()

    assert [row["name"] for row in body["outcomes"]] == [
        "Test Sevadar Carded",
        "Test Sevadar Alpha",
        "Test Sevadar Beta",
    ]
    assert [row["order"] for row in body["numbers"]] == [1, 2, 3]


def test_preview_reports_untimed_attendance(world: _World, admin: User, authz_client: Any) -> None:
    sevadar = world.sevadar("Untimed", world.pool, mobile="0412 000 301")
    attendance = world.attend_untimed(sevadar, MONDAY)
    undated = world.attend_untimed(sevadar, None)
    audience = _create(authz_client, world)

    body = authz_client.post(
        f"{API}/audiences/{audience['id']}/preview", json={"as_of": AS_OF.isoformat()}
    ).json()

    assert body["untimed_attendance"] == [
        {
            "attendance_id": attendance.id,
            "card_number": 101,
            "name": "Test Sevadar Untimed",
            "business_day": "2026-10-19",
        },
        {
            "attendance_id": undated.id,
            "card_number": 101,
            "name": "Test Sevadar Untimed",
            "business_day": None,
        },
    ]
    assert body["untimed_total"] == 2
    assert body["numbers"] == []
    assert body["outcomes"] == [
        {
            "card_number": 101,
            "name": "Test Sevadar Untimed",
            "kept": False,
            "reason": "Below attendance threshold",
        }
    ]


def test_preview_defaults_as_of_to_the_centre_today(
    monkeypatch: pytest.MonkeyPatch, world: _World, admin: User, authz_client: Any
) -> None:
    seen: list[str] = []

    def fake_today(_db: Session, centre_id: str) -> date:
        seen.append(centre_id)
        return AS_OF

    monkeypatch.setattr("app.api.routes.comms.centre_today", fake_today)
    audience = _create(authz_client, world)

    body = authz_client.post(f"{API}/audiences/{audience['id']}/preview", json={}).json()

    assert body["as_of"] == "2026-10-28"
    assert seen == [world.centre.id]


def test_preview_rejects_deactivated_team_area(
    session: Session, world: _World, admin: User, authz_client: Any
) -> None:
    world.sevadar("Would Be Kept", world.pool, mobile="0412 000 401")
    audience = _create(authz_client, world, attendance_enabled=False)
    world.pool.is_active = False
    session.add(world.pool)
    session.commit()

    response = authz_client.post(f"{API}/audiences/{audience['id']}/preview", json={})

    assert response.status_code == 422
    assert "not active" in response.json()["detail"]


def test_preview_rejects_team_area_moved_outside_category(
    session: Session, world: _World, admin: User, authz_client: Any
) -> None:
    audience = _create(authz_client, world)
    world.pool.parent_id = world.satsang.id
    session.add(world.pool)
    session.commit()

    response = authz_client.post(f"{API}/audiences/{audience['id']}/preview", json={})

    assert response.status_code == 422


@pytest.mark.parametrize(
    ("as_of", "expected"),
    [
        (date(1, 1, 1), 422),
        (date(1999, 12, 31), 422),
        (date(2000, 1, 1), 200),
        (utc_now().date() + timedelta(days=366), 200),
        (utc_now().date() + timedelta(days=367), 422),
    ],
)
def test_preview_as_of_must_be_in_range(
    world: _World, admin: User, authz_client: Any, as_of: date, expected: int
) -> None:
    audience = _create(authz_client, world)

    response = authz_client.post(
        f"{API}/audiences/{audience['id']}/preview", json={"as_of": as_of.isoformat()}
    )

    assert response.status_code == expected, response.text


def test_preview_rejects_a_window_that_starts_before_year_one(
    session: Session, world: _World, admin: User, authz_client: Any
) -> None:
    audience = _create(authz_client, world)
    stored = session.get(CommsAudience, audience["id"])
    assert stored is not None
    stored.attendance_window_months = 24_000
    session.add(stored)
    session.commit()

    response = authz_client.post(
        f"{API}/audiences/{audience['id']}/preview", json={"as_of": "2000-01-01"}
    )

    assert response.status_code == 422
    assert "earliest supported date" in response.json()["detail"]


def test_preview_is_access_audited_with_counts_only(
    session: Session, world: _World, admin: User, authz_client: Any
) -> None:
    world.sevadar("Audited", world.pool, mobile="0412 000 501")
    world.sevadar("No Mobile", world.pool)
    audience = _create(authz_client, world, attendance_enabled=False)

    response = authz_client.post(
        f"{API}/audiences/{audience['id']}/preview", json={"as_of": AS_OF.isoformat()}
    )

    assert response.status_code == 200, response.text
    # The route must commit the audit row itself; a rollback here would drop it otherwise.
    session.rollback()
    rows = _audit_rows(session, "comms.preview")
    assert [
        (row.entity_type, row.entity_id, row.created_by, row.centre_id, row.event_class)
        for row in rows
    ] == [("comms_audience", audience["id"], admin.id, world.centre.id, "ACCESS_ACTIVITY")]
    assert rows[0].new_value == "numbers=1, action_needed=1"
    stored_text = " ".join(
        str(part) for part in (rows[0].field, rows[0].old_value, rows[0].new_value, rows[0].reason)
    )
    for forbidden in ("412000501", "412 000 501", "Test Sevadar", "Audited", "No Mobile"):
        assert forbidden not in stored_text
