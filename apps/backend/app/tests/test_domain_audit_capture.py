"""Core domain audit capture — catalog writers for sangat/attendance/ref data."""

from __future__ import annotations

import pytest
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.audit_service import record_field_changes, record_registered

pytestmark = pytest.mark.unit


def _add_actor(session: Session, actor_id: str) -> None:
    session.add(User(id=actor_id, username=actor_id, email=f"{actor_id}@example.org"))
    role = session.exec(select(RoleModel).where(RoleModel.name == "NATIONAL_ADMIN")).one()
    session.add(UserCentreRole(user_id=actor_id, role_id=role.id, centre_id=None))
    session.flush()


def test_sangat_and_attendance_actions_persist(session: Session) -> None:
    centre = Centre(name="Audit Centre", code="AUD", state="NSW")
    session.add(centre)
    _add_actor(session, "actor-1")

    record_registered(
        session,
        action="sangat.create",
        entity_type="sangat",
        entity_id="sangat-1",
        actor_id="actor-1",
        centre_id=centre.id,
        field="status",
        new_value="ACTIVE",
    )
    record_registered(
        session,
        action="attendance.record",
        entity_type="sevadar_attendance",
        entity_id="att-1",
        actor_id="actor-1",
        centre_id=centre.id,
        field="start_time",
        new_value="2026-08-05T01:00:00",
    )
    record_registered(
        session,
        action="centre.create",
        entity_type="centre",
        entity_id=centre.id,
        actor_id="actor-1",
        centre_id=centre.id,
        field="code",
        new_value="AUD",
    )
    record_field_changes(
        session,
        entity_type="sangat",
        entity_id="sangat-1",
        actor_id="actor-1",
        centre_id=centre.id,
        before={"mobile": "0400000000", "suburb": None},
        after={"mobile": "0411111111", "suburb": "Clayton"},
        action="sangat.update",
    )
    session.commit()

    rows = session.exec(select(AuditLog).order_by(AuditLog.action, AuditLog.field)).all()
    actions = {r.action for r in rows}
    assert actions == {
        "sangat.create",
        "sangat.update",
        "attendance.record",
        "centre.create",
    }
    assert {r.event_class for r in rows} == {"DOMAIN_CHANGE"}
    update_fields = {r.field for r in rows if r.action == "sangat.update"}
    assert update_fields == {"mobile", "suburb"}


def test_rotation_and_waitlist_lifecycle_actions_persist(session: Session) -> None:
    _add_actor(session, "actor-1")
    record_registered(
        session,
        action="waitlist.create",
        entity_type="waitlist_entry",
        entity_id="wl-1",
        actor_id="actor-1",
        centre_id="centre-1",
        field="sangat_id",
        new_value="sangat-1",
    )
    record_registered(
        session,
        action="rotation.cycle_create",
        entity_type="rotation_cycle",
        entity_id="cycle-1",
        actor_id="actor-1",
        centre_id="centre-1",
        field="status",
        new_value="DRAFT",
    )
    record_registered(
        session,
        action="seva.create",
        entity_type="seva",
        entity_id="seva-1",
        actor_id="actor-1",
        centre_id="centre-1",
        field="seva_area_id",
        new_value="area-1",
    )
    session.commit()
    assert len(session.exec(select(AuditLog)).all()) == 3
