"""Migration 0139: each pre-existing card gets its own tab (query name)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

pytestmark = pytest.mark.integration


@pytest.mark.integration
def test_migration_0139_gives_each_card_its_own_tab(tmp_path: Path) -> None:
    db_path = tmp_path / "reports-tabs.db"
    db_url = f"sqlite:///{db_path}"
    previous = os.environ.get("DB_URL")
    os.environ["DB_URL"] = db_url
    engine = None
    try:
        config = Config("alembic.ini")
        config.set_main_option("sqlalchemy.url", db_url)
        command.upgrade(config, "0138_reports_dashboard")

        engine = create_engine(db_url)
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO saved_query (id, name, sql, created_at, updated_at) "
                    "VALUES ('q1', 'Query Alpha', 'SELECT 1', "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO dashboard (id, name, created_at, updated_at) "
                    "VALUES ('d1', 'Dash', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO dashboard_card "
                    "(id, dashboard_id, saved_query_id, position, chart_type, "
                    "created_at, updated_at) "
                    "VALUES ('c1', 'd1', 'q1', 0, 'table', "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )

        command.upgrade(config, "head")

        with engine.connect() as conn:
            tabs = conn.execute(
                text("SELECT name, position FROM dashboard_tab WHERE dashboard_id = 'd1'")
            ).fetchall()
            tab_id = conn.execute(
                text("SELECT tab_id FROM dashboard_card WHERE id = 'c1'")
            ).scalar_one()
        assert tabs == [("Query Alpha", 0)]
        assert tab_id is not None
    finally:
        if engine is not None:
            engine.dispose()
        if previous is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous
