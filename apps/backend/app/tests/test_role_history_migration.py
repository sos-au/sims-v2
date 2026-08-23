"""Dialect-specific SQL coverage for temporal role history migration guards."""

from __future__ import annotations

from importlib import import_module

import pytest

migration = import_module("app.alembic.versions.0113_role_history_integrity")
pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("restore", "required_fragments"),
    [
        (
            migration._restore_postgresql_guards,
            (
                "pg_advisory_xact_lock",
                "CREATE OR REPLACE FUNCTION",
                "IS NOT DISTINCT FROM",
                "CREATE TRIGGER trg_role_assignment_interval_guard",
            ),
        ),
        (
            migration._restore_mysql_guards,
            (
                "CREATE TRIGGER trg_role_interval_insert",
                "CREATE TRIGGER trg_role_interval_update",
                "FOR UPDATE",
                "<=>",
                "SIGNAL SQLSTATE",
            ),
        ),
    ],
)
def test_temporal_guard_sql_covers_supported_server_dialects(
    monkeypatch, restore, required_fragments
):
    statements: list[str] = []
    monkeypatch.setattr(migration.op, "execute", statements.append)

    restore()

    sql = "\n".join(statements)
    for fragment in required_fragments:
        assert fragment in sql
