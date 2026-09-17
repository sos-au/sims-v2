"""Regression coverage for the published rotation uniqueness migration."""

from __future__ import annotations

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from app.models.centre import Centre
from app.models.rotation import CycleStatus, RotationCycle
from app.models.seva_area import EventType, SevaArea

pytestmark = pytest.mark.integration


def test_finished_history_can_coexist_with_one_open_cycle(migrated_session: Session) -> None:
    centre = Centre(name="Migrated Rotation Centre", code="MRC")
    migrated_session.add(centre)
    migrated_session.flush()

    event_type = EventType(code="ROT-MIGRATED", name="Migrated rotation")
    category = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event_type.id,
        name="Migrated category",
        code="ROT.MIGRATED.CATEGORY",
        depth=0,
    )
    migrated_session.add_all([event_type, category])
    migrated_session.flush()

    open_cycle = RotationCycle(
        centre_id=centre.id,
        category_area_id=category.id,
        name="Open cycle",
        cycle_year=2026,
        status=CycleStatus.DRAFT,
    )
    finished_cycle = RotationCycle(
        centre_id=centre.id,
        category_area_id=category.id,
        name="Finished cycle",
        cycle_year=2026,
        status=CycleStatus.COMPLETE,
    )
    migrated_session.add_all([open_cycle, finished_cycle])
    migrated_session.commit()

    replacement = RotationCycle(
        centre_id=centre.id,
        category_area_id=category.id,
        name="Replacement cycle",
        cycle_year=2026,
        status=CycleStatus.DRAFT,
    )
    migrated_session.add(replacement)
    with pytest.raises(IntegrityError):
        migrated_session.commit()
    migrated_session.rollback()
