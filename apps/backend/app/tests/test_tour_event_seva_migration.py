"""Publication starts empty; duplicate, orphan and data-losing writes are rejected."""

from datetime import date

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import MetaData, Table, event, inspect
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, create_engine, select

from app.core.time import utc_now
from app.models.base import new_uuid
from app.tests.test_allocation_report import _make_centre, _make_event, _taxonomy

pytestmark = [pytest.mark.integration, pytest.mark.migration]


def test_upgrade_empty_roundtrip_and_protect_published_days(tmp_path, monkeypatch):
    db_url = f"sqlite:///{tmp_path / 'publication.db'}"
    monkeypatch.setenv("DB_URL", db_url)
    cfg = Config("alembic.ini")
    before, after = "0157_tour_coordinator", "0158_tour_event_seva_days"
    command.upgrade(cfg, after)
    engine = create_engine(db_url)
    event.listen(
        engine, "connect", lambda connection, _: connection.execute("PRAGMA foreign_keys=ON")
    )
    try:
        days = Table("tour_event_seva_day", MetaData(), autoload_with=engine)
        with Session(engine) as db:
            assert not db.execute(select(days)).all()
        command.downgrade(cfg, before)
        assert not inspect(engine).has_table("tour_event_seva_day")
        command.upgrade(cfg, after)
        with Session(engine) as db:
            centre = _make_centre(db, "TES", "Roster Centre")
            et, _, _, leaf = _taxonomy(db, suffix="Roster", parent_centre_id=centre.id)
            tour = _make_event(db, centre_id=centre.id, event_type_id=et.id, name="Master Tour")
            values = dict(
                allocation_id="draft",
                submission_id="unlinked",
                source_location_slug="adelaide",
                display_name="Visiting applicant",
                event_id=tour.id,
                seva_area_id=leaf.id,
                area_label=leaf.name,
                service_date=date(2027, 5, 1),
                verified_reference_hash="r" * 64,
                created_at=utc_now(),
                updated_at=utc_now(),
            )
            db.execute(days.insert().values(id=new_uuid(), **values))
            db.commit()
            for changes in ({}, {"submission_id": "replayed-eoi"}, {"event_id": "nonexistent"}):
                with pytest.raises(IntegrityError):
                    db.execute(days.insert().values(id=new_uuid(), **(values | changes)))
                    db.commit()
                db.rollback()
            assert len(db.execute(select(days)).all()) == 1
        with pytest.raises(RuntimeError, match="published tour seva"):
            command.downgrade(cfg, before)
    finally:
        engine.dispose()
