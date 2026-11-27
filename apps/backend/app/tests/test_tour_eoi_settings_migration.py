"""The migration changes no live settings and will not accidentally discard a saved credential."""

import pytest
from alembic import command
from alembic.config import Config
from sqlmodel import Session, create_engine, select

from app.models.tour_eoi_settings import TourEoiFeedSettings

pytestmark = [pytest.mark.integration, pytest.mark.migration]


def test_new_table_starts_empty_and_downgrade_protects_a_saved_configuration(tmp_path, monkeypatch):
    db_url = f"sqlite:///{tmp_path / 'migration.db'}"
    monkeypatch.setenv("DB_URL", db_url)
    config = Config("alembic.ini")
    old, new = "0155_tour_contact_links", "0156_tour_feed_settings"
    command.upgrade(config, old)
    command.upgrade(config, new)
    engine = create_engine(db_url)
    try:
        with Session(engine) as db:
            assert not db.exec(select(TourEoiFeedSettings)).all()
        command.downgrade(config, old)
        command.upgrade(config, new)
        with Session(engine) as db:
            db.add(
                TourEoiFeedSettings(
                    version=1,
                    api_url="",
                    location_centres="melbourne:MEL",
                    legacy_location="melbourne",
                    legacy_centre_code="MEL",
                    scope_legacy=False,
                    include_guests=False,
                    sync_enabled=False,
                    interval_minutes=60,
                )
            )
            db.commit()
        with pytest.raises(RuntimeError, match="backup"):
            command.downgrade(config, old)
        with Session(engine) as db:
            assert db.get(TourEoiFeedSettings, 1).interval_minutes == 60
    finally:
        engine.dispose()
