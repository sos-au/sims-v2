"""Regression tests for Sevadar identifier and field removal migrations."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import inspect, text
from sqlmodel import Session, create_engine

from app.tests.conftest import _run_migrations, insert_historical_centre

pytestmark = pytest.mark.integration


def test_sevadar_identifier_migration_renames_and_backfills_card_id(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'sevadar-identifiers.db'}"
    _run_migrations(db_url, "0123_restore_rotation_cycle_uniqueness")
    engine = create_engine(db_url)
    try:
        with Session(engine) as session:
            centre = insert_historical_centre(
                session,
                name="Melbourne",
                code="MEL",
                state="VIC",
            )
            insert_historical_centre(
                session,
                name="Launceston",
                code="LST",
                state="TAS",
            )
            insert_historical_centre(
                session,
                name="Hobart",
                code="HBA",
                state="TAS",
            )
            session.execute(
                text(
                    "INSERT INTO sangat "
                    "(id, centre_id, first_name, last_name, status, created_at, updated_at) "
                    "VALUES ('sangat-1', :centre_id, 'Test', 'Sevadar', 'ACTIVE', "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                ),
                {"centre_id": centre.id},
            )
            session.execute(
                text(
                    "INSERT INTO sevadar "
                    "(id, sangat_id, status, birth_year, year_initiated, "
                    "legacy_sevadar_id, created_at, updated_at) "
                    "VALUES ('sevadar-1', 'sangat-1', 'Active', 1990, 2010, 42, "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )
            session.execute(
                text(
                    "INSERT INTO emergency_contact "
                    "(id, sevadar_id, name, phone, relationship, is_primary, "
                    "created_at, updated_at) "
                    "VALUES ('contact-1', 'sevadar-1', 'Parent', '0400000000', "
                    "'PARENT', 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )
            session.commit()
    finally:
        engine.dispose()

    _run_migrations(db_url)
    engine = create_engine(db_url)
    try:
        columns = {column["name"] for column in inspect(engine).get_columns("sevadar")}
        assert "legacy_sevadar_id" not in columns
        assert "simsv1_sevadar_id" in columns
        assert "simsv1_card_id" not in columns
        assert "card_id" in columns
        assert "year_initiated" not in columns
        with engine.connect() as connection:
            row = connection.execute(
                text("SELECT simsv1_sevadar_id, card_id FROM sevadar WHERE id = 'sevadar-1'")
            ).one()
            contact = connection.execute(
                text("SELECT name, phone FROM emergency_contact WHERE id = 'contact-1'")
            ).one()
        assert row == (42, "342")
        assert contact == ("Parent", "0400000000")
    finally:
        engine.dispose()
