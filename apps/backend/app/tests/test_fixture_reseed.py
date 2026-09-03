"""Fixture taxonomy reseed regression tests against migrated SQLite."""

from __future__ import annotations

import pytest

from app.fixtures import fixture_id, sangat_fixture_id, seed_demo_data, seed_reference_data
from app.models.sangat import GenderEnum, Sangat
from app.models.seva import Seva, SevaRole, SevaStatus
from app.models.seva_area import Event, EventType, SevaArea
from app.models.sevadar import Sevadar

pytestmark = pytest.mark.integration


def test_demo_seed_remaps_old_event_and_seva_together(migrated_session) -> None:
    seed_reference_data(migrated_session)
    centre_id = fixture_id("centre", "melbourne")
    old_event_type = EventType(
        id=fixture_id("event-type", "weekly-satsang"),
        code="SATSANG",
        name="Weekly satsang",
    )
    category = SevaArea(
        id=fixture_id("seva-area", "community-seva"),
        parent_centre_id=centre_id,
        event_type_id=old_event_type.id,
        name="Community Seva",
        code="REGS.COMMUNITY",
        depth=0,
    )
    area = SevaArea(
        id=fixture_id("seva-area", "kitchen"),
        parent_centre_id=centre_id,
        event_type_id=old_event_type.id,
        parent_id=category.id,
        name="Kitchen",
        code="REGS.KITCHEN",
        depth=1,
    )
    leaf = SevaArea(
        parent_centre_id=centre_id,
        event_type_id=old_event_type.id,
        parent_id=area.id,
        name="Kitchen",
        code="REGS.KITCHEN.KITCHEN",
        depth=2,
    )
    event = Event(
        id=fixture_id("event", "mel-sunday-satsang"),
        centre_id=centre_id,
        event_type_id=old_event_type.id,
        name="Melbourne Sunday satsang",
    )
    migrated_session.add(old_event_type)
    migrated_session.add(category)
    migrated_session.add(area)
    migrated_session.add(leaf)
    migrated_session.add(event)
    migrated_session.commit()

    sangat = Sangat(
        id=sangat_fixture_id("mel-bedi-mira"),
        centre_id=centre_id,
        first_name="Mira",
        last_name="Bedi",
        gender=GenderEnum.FEMALE,
    )
    sevadar = Sevadar(
        id=fixture_id("sevadar", "mel-bedi-mira"),
        sangat_id=sangat.id,
    )
    seva = Seva(
        id=fixture_id("seva", "mel-mira-kitchen"),
        sevadar_id=sevadar.id,
        event_id=event.id,
        seva_area_id=leaf.id,
        role=SevaRole.RELIEF_SEVADAR,
        status=SevaStatus.ACTIVE,
    )
    migrated_session.add(sangat)
    migrated_session.add(sevadar)
    migrated_session.add(seva)
    migrated_session.commit()

    seed_demo_data(migrated_session)

    remapped_event = migrated_session.get(Event, event.id)
    remapped_seva = migrated_session.get(Seva, seva.id)
    assert remapped_event is not None
    assert remapped_event.event_type_id == fixture_id("legacy-event-type", "REGS")
    assert remapped_seva is not None
    assert remapped_seva.event_id == remapped_event.id
    assert remapped_seva.seva_area_id == fixture_id("legacy-seva-sub-area", "1088")
    assert migrated_session.get(EventType, old_event_type.id) is None
