"""Revision 0141: widen sevarole with tour secondary values."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import event, text
from sqlmodel import Session, create_engine

from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.models.centre import Centre
from app.models.sangat import Sangat
from app.models.seva import Seva, SevaRole
from app.models.seva_area import Event, EventType, SevaArea
from app.models.sevadar import Sevadar
from app.tests.conftest import _run_migrations

pytestmark = pytest.mark.unit

UNTIL_0140 = "0140_comms_management"
SECONDARY_ROLES = ("SECONDARY", "SECONDARY_BEFORE", "SECONDARY_AFTER")


def _engine(db_url: str):
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    return engine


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


def _role_check(db_url: str) -> str:
    engine = _engine(db_url)
    try:
        with engine.connect() as connection:
            row = connection.execute(
                text("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'seva'")
            ).scalar_one()
    finally:
        engine.dispose()
    assert isinstance(row, str)
    return row


def _seed_secondary_row(db_url: str, role: SevaRole) -> str:
    engine = _engine(db_url)
    try:
        with Session(engine) as session:
            centre = Centre(name="Secondary Centre", code="SEC", state="NSW")
            event_type = EventType(code="ET-SEC", name="Secondary type")
            session.add_all([centre, event_type])
            session.flush()
            area = SevaArea(
                parent_centre_id=centre.id,
                event_type_id=event_type.id,
                name="Secondary Area",
                code="SEC.AREA",
                depth=0,
            )
            session.add(area)
            session.flush()
            sangat = Sangat(centre_id=centre.id, first_name="Sec", last_name="Sevadar")
            session.add(sangat)
            session.flush()
            sevadar = Sevadar(sangat_id=sangat.id, simsv1_sevadar_id=914101)
            session.add(sevadar)
            session.flush()
            event = Event(
                centre_id=centre.id,
                event_type_id=event_type.id,
                name="Secondary Event",
                is_active=True,
            )
            session.add(event)
            session.flush()
            seva = Seva(
                sevadar_id=sevadar.id,
                event_id=event.id,
                seva_area_id=area.id,
                role=role,
            )
            session.add(seva)
            session.commit()
            return seva.id
    finally:
        engine.dispose()


@pytest.mark.migration
def test_seva_secondary_roles_migration_round_trip(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'secondary-roles.db'}"
    _run_migrations(db_url)

    sql = _role_check(db_url)
    for value in SECONDARY_ROLES:
        assert f"'{value}'" in sql

    seva_id = _seed_secondary_row(db_url, SevaRole.SECONDARY_BEFORE)
    engine = _engine(db_url)
    try:
        with engine.connect() as connection:
            role = connection.execute(
                text("SELECT role FROM seva WHERE id = :id"), {"id": seva_id}
            ).scalar_one()
    finally:
        engine.dispose()
    assert role == "SECONDARY_BEFORE"

    _alembic(db_url, "downgrade", UNTIL_0140)
    sql = _role_check(db_url)
    for value in SECONDARY_ROLES:
        assert f"'{value}'" not in sql

    engine = _engine(db_url)
    try:
        with engine.connect() as connection:
            role = connection.execute(
                text("SELECT role FROM seva WHERE id = :id"), {"id": seva_id}
            ).scalar_one()
    finally:
        engine.dispose()
    assert role == "SEVADAR"

    _alembic(db_url, "upgrade", "head")
    sql = _role_check(db_url)
    for value in SECONDARY_ROLES:
        assert f"'{value}'" in sql
