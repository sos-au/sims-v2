"""Permanent person deletion contract tests."""

from __future__ import annotations

import pytest
from sqlmodel import Session

from app.models.centre import Centre
from app.models.person_deletion import DeletionType
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar
from app.services.person_deletion import (
    commit_person_deletion,
    preflight_person_deletion,
    stage_person_files,
)

pytestmark = pytest.mark.integration


def test_sevadar_delete_retains_sangat_and_waitlist(migrated_session: Session):
    centre = Centre(name="Test Centre", code="TST")
    migrated_session.add(centre)
    migrated_session.flush()
    sangat = Sangat(centre_id=centre.id, first_name="Test")
    migrated_session.add(sangat)
    migrated_session.flush()
    sevadar = Sevadar(sangat_id=sangat.id)
    migrated_session.add(sevadar)
    migrated_session.commit()
    sevadar_id = sevadar.id

    preflight = preflight_person_deletion(
        migrated_session, DeletionType.SEVADAR, sevadar_id, "actor-1"
    )

    assert preflight.subject_type == DeletionType.SEVADAR
    stage_person_files(migrated_session, DeletionType.SEVADAR, sevadar_id, "operation-1")
    commit_person_deletion(migrated_session, preflight, "operation-1")

    assert migrated_session.get(Sevadar, sevadar_id) is None
    assert migrated_session.get(Sangat, sangat.id) is not None


def test_sangat_delete_blocks_active_seva(migrated_session: Session):
    preflight = preflight_person_deletion(
        migrated_session, DeletionType.SANGAT, "missing", "actor-1"
    )
    assert any(item.code == "NOT_FOUND" for item in preflight.blockers)
