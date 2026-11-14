"""Revision 0147: one active-seva check-in rule per centre."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import event, text
from sqlalchemy.exc import IntegrityError
from sqlmodel import create_engine

from app.core.sqlite import configure_sqlite_connection, engine_connect_args

pytestmark = [pytest.mark.unit, pytest.mark.migration]

BEFORE = "0146_manual_attendance_review"
AFTER = "0147_check_in_active_seva_rule"
INDEX = "uq_check_in_rule_active_seva"


def _alembic(db_url: str, action: str, revision: str) -> None:
    previous = os.environ.get("DB_URL")
    os.environ["DB_URL"] = db_url
    try:
        config = Config("alembic.ini")
        config.set_main_option("sqlalchemy.url", db_url)
        getattr(command, action)(config, revision)
    finally:
        if previous is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous


def _engine(db_url: str):
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    return engine


def _indexes(connection) -> set[str]:
    return {row[1] for row in connection.execute(text("PRAGMA index_list(check_in_rule)"))}


def _insert_rule(connection, rule_id: str, rule_type: str) -> None:
    connection.execute(
        text(
            "INSERT INTO check_in_rule (id, created_at, updated_at, centre_id, rule_type, "
            "is_active) VALUES (:id, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 'centre-x', "
            ":rule_type, 1)"
        ),
        {"id": rule_id, "rule_type": rule_type},
    )


@pytest.fixture
def db(tmp_path: Path):
    db_url = f"sqlite:///{tmp_path / 'rule.db'}"
    _alembic(db_url, "upgrade", BEFORE)
    engine = _engine(db_url)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO centre (id, name, code, state, centre_type, timezone, is_active, "
                "topology_version, created_at, updated_at) VALUES ('centre-x', 'Test Centre', "
                "'TCX', 'VIC', 'PARENT', 'Australia/Melbourne', 1, 1, CURRENT_TIMESTAMP, "
                "CURRENT_TIMESTAMP)"
            )
        )
    yield db_url, engine
    engine.dispose()


def test_upgrade_allows_one_rule_per_centre_and_downgrade_removes_index(db) -> None:
    db_url, engine = db
    _alembic(db_url, "upgrade", AFTER)
    with engine.begin() as connection:
        assert INDEX in _indexes(connection)
        _insert_rule(connection, "rule-1", "REQUIRED_ACTIVE_SEVA")
        _insert_rule(connection, "rule-tour", "REQUIRED_TOUR_ASSIGNMENT")
    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            _insert_rule(connection, "rule-2", "REQUIRED_ACTIVE_SEVA")
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM check_in_rule WHERE id = 'rule-1'"))
    _alembic(db_url, "downgrade", BEFORE)
    with engine.connect() as connection:
        assert INDEX not in _indexes(connection)


def test_downgrade_refuses_while_an_active_seva_rule_exists(db) -> None:
    db_url, engine = db
    _alembic(db_url, "upgrade", AFTER)
    with engine.begin() as connection:
        _insert_rule(connection, "rule-1", "REQUIRED_ACTIVE_SEVA")
    with pytest.raises(RuntimeError, match="1 active seva check-in rule exists"):
        _alembic(db_url, "downgrade", BEFORE)
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM check_in_rule"))
    _alembic(db_url, "downgrade", BEFORE)
