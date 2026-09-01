"""Permanent person deletion contract tests."""

from __future__ import annotations

import pytest
from datetime import date
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.family import Family, FamilySangat
from app.models.person_deletion import DeletionOperation, DeletionType
from app.models.sangat import Sangat
from app.models.seva import Seva
from app.models.seva_area import Event, EventType, SevaArea
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.role_enum import Role as RoleEnum
from app.models.user import Role as RoleModel, User, UserCentreRole
from app.models.waitlist import WaitlistEntry, WaitlistType
from app.services.person_deletion import (
    commit_person_deletion,
    preflight_person_deletion,
    stage_person_files,
)

pytestmark = pytest.mark.integration


def test_sevadar_delete_retains_sangat_family_and_waitlist(migrated_session: Session):
    role = migrated_session.exec(select(RoleModel).where(RoleModel.name == RoleEnum.NATIONAL_ADMIN.value)).one()
    migrated_session.add(UserCentreRole(user_id="actor-1", role_id=role.id, centre_id=None))
    centre = Centre(name="Test Centre", code="TST")
    migrated_session.add(User(id="actor-1", username="actor-1"))
    migrated_session.add(centre)
    migrated_session.flush()
    sangat = Sangat(centre_id=centre.id, first_name="Test")
    family = Family(centre_id=centre.id, suburb="Test suburb")
    waitlist_type = WaitlistType(code="TEST", name="Test waitlist", centre_id=centre.id)
    migrated_session.add_all([sangat, family, waitlist_type])
    migrated_session.flush()
    sevadar = Sevadar(sangat_id=sangat.id)
    family_link = FamilySangat(family_id=family.id, sangat_id=sangat.id)
    waitlist = WaitlistEntry(
        sangat_id=sangat.id,
        waitlist_type_id=waitlist_type.id,
        centre_id=centre.id,
        original_waitlisted_at=date(2026, 1, 1),
    )
    migrated_session.add_all([sevadar, family_link, waitlist])
    migrated_session.commit()
    sevadar_id = sevadar.id

    preflight = preflight_person_deletion(
        migrated_session, DeletionType.SEVADAR, sevadar_id, "actor-1"
    )

    assert preflight.subject_type == DeletionType.SEVADAR
    assert preflight.counts["waitlist"] == 1
    assert "WAITLIST" in preflight.required_confirmations
    stage_person_files(migrated_session, DeletionType.SEVADAR, sevadar_id, "operation-1")
    commit_person_deletion(migrated_session, preflight, "operation-1")

    assert migrated_session.get(Sevadar, sevadar_id) is None
    assert migrated_session.get(Sangat, sangat.id) is not None
    assert migrated_session.get(Family, family.id) is not None
    assert migrated_session.get(WaitlistEntry, waitlist.id) is not None


def test_sangat_delete_blocks_active_seva(migrated_session: Session):
    centre = Centre(name="Seva Centre", code="SEVA")
    event_type = EventType(code="SEVA-EVENT", name="Seva event")
    migrated_session.add_all([centre, event_type])
    migrated_session.flush()
    area = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event_type.id,
        name="Seva area",
        code="SEVA.AREA",
        depth=2,
    )
    event = Event(
        centre_id=centre.id,
        event_type_id=event_type.id,
        name="Active event",
        is_active=True,
    )
    sangat = Sangat(centre_id=centre.id, first_name="Active")
    migrated_session.add_all([area, event, sangat])
    migrated_session.flush()
    sevadar = Sevadar(sangat_id=sangat.id, status=SevadarStatus.ACTIVE)
    migrated_session.add(sevadar)
    migrated_session.flush()
    migrated_session.add(
        Seva(
            sevadar_id=sevadar.id,
            event_id=event.id,
            seva_area_id=area.id,
        )
    )
    migrated_session.commit()

    preflight = preflight_person_deletion(
        migrated_session, DeletionType.SANGAT, sangat.id, "actor-1"
    )
    assert any(item.code == "ACTIVE_SEVA" for item in preflight.blockers)
    assert "ACTIVE_SEVADAR" in preflight.required_confirmations


def test_sangat_delete_removes_owned_graph(migrated_session: Session):
    centre = Centre(name="Owned Centre", code="OWNED")
    role = migrated_session.exec(select(RoleModel).where(RoleModel.name == RoleEnum.NATIONAL_ADMIN.value)).one()
    migrated_session.add_all([
        centre,
        User(id="actor-1", username="actor-1"),
        UserCentreRole(user_id="actor-1", role_id=role.id, centre_id=None),
    ])
    migrated_session.flush()
    sangat = Sangat(centre_id=centre.id, first_name="Owned")
    family = Family(centre_id=centre.id)
    waitlist_type = WaitlistType(code="OWNED", name="Owned waitlist", centre_id=centre.id)
    migrated_session.add_all([sangat, family, waitlist_type])
    migrated_session.flush()
    sevadar = Sevadar(sangat_id=sangat.id)
    family_link = FamilySangat(family_id=family.id, sangat_id=sangat.id)
    waitlist = WaitlistEntry(
        sangat_id=sangat.id,
        waitlist_type_id=waitlist_type.id,
        centre_id=centre.id,
        original_waitlisted_at=date(2026, 1, 1),
    )
    migrated_session.add_all([sevadar, family_link, waitlist])
    sangat_id, sevadar_id, family_id = sangat.id, sevadar.id, family.id
    family_link_id, waitlist_id = family_link.id, waitlist.id
    migrated_session.commit()

    preflight = preflight_person_deletion(
        migrated_session, DeletionType.SANGAT, sangat_id, "actor-1"
    )
    assert not preflight.blockers
    stage_person_files(migrated_session, DeletionType.SANGAT, sangat_id, "operation-owned")
    commit_person_deletion(migrated_session, preflight, "operation-owned")

    assert migrated_session.get(Sangat, sangat_id) is None
    assert migrated_session.get(Sevadar, sevadar_id) is None
    assert migrated_session.get(Family, family_id) is None
    assert migrated_session.get(FamilySangat, family_link_id) is None
    assert migrated_session.get(WaitlistEntry, waitlist_id) is None

    operation = migrated_session.get(DeletionOperation, "operation-owned")
    event = migrated_session.exec(
        select(AuditLog).where(
            AuditLog.entity_id == "operation-owned",
            AuditLog.action == "person.delete",
        )
    ).one()
    assert operation is not None
    assert operation.staged_keys == []
    assert event.new_value is not None
    assert "SANGAT" in event.new_value
    assert "Owned" not in event.new_value
    for identifier in (sangat_id, sevadar_id, family_id, family_link_id, waitlist_id):
        assert identifier not in event.new_value
