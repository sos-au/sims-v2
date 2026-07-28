"""Tests for the Plan 18 backend test harness."""

from __future__ import annotations

import pytest
from sqlalchemy import text

pytestmark = pytest.mark.integration


def test_migrated_session_has_alembic_version(migrated_session):
    version = migrated_session.exec(text("select version_num from alembic_version")).one()
    assert version


def test_migrated_sqlite_enables_foreign_keys(migrated_session):
    enabled = migrated_session.exec(text("pragma foreign_keys")).one()
    assert enabled[0] == 1
