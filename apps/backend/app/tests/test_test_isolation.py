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


def test_migrated_sqlite_uses_local_runtime_pragmas(migrated_session):
    expected = {
        "busy_timeout": 10000,
        "synchronous": 1,
        "temp_store": 2,
        "cache_size": -32000,
    }

    for pragma, value in expected.items():
        row = migrated_session.exec(text(f"pragma {pragma}")).one()
        assert row[0] == value
