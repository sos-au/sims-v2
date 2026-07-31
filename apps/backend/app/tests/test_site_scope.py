"""Migrated site-scope foundation coverage."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlmodel import Session

from app.core.time import centre_timezone
from app.models.centre import Centre, CentreType

pytestmark = [pytest.mark.integration, pytest.mark.regression]


def test_migrated_centre_has_topology_timezone_and_parent_fk(migrated_session: Session) -> None:
    parent = Centre(name="Perth Parent", code="PER", state="WA")
    migrated_session.add(parent)
    migrated_session.flush()
    satellite = Centre(
        name="Perth Satellite",
        code="PRS",
        state="WA",
        centre_type=CentreType.SATELLITE,
        parent_centre_id=parent.id,
    )
    migrated_session.add(satellite)
    migrated_session.commit()

    assert centre_timezone(migrated_session, parent.id).key == "Australia/Perth"
    columns = migrated_session.execute(text("PRAGMA table_info('centre')")).all()
    column_names = {row[1] for row in columns}
    assert {"centre_type", "parent_centre_id", "timezone"} <= column_names

    foreign_keys = migrated_session.execute(text("PRAGMA foreign_key_list('centre')")).all()
    assert any(row[2] == "centre" and row[3] == "parent_centre_id" for row in foreign_keys)
