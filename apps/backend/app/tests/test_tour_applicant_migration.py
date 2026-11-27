"""Exercise the EOI-only change on a database that already has a saved plan."""

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import MetaData, Table, insert, select
from sqlmodel import Session, create_engine

from app.core.time import utc_now
from app.models.base import new_uuid
from app.models.seva_area import Event, EventType, SevaArea
from app.models.seva_demand import SevaDemand
from app.models.tour_eoi import TourEoiSubmission
from app.tests.tour_eoi_support import make_centre, make_sevadar

pytestmark = [pytest.mark.integration, pytest.mark.migration]


def test_migrate_existing_placement_then_save_eoi_without_person(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'applicant-upgrade.db'}"
    monkeypatch.setenv("DB_URL", url)
    config = Config("alembic.ini")
    command.upgrade(config, "0151_tour_eoi_sources")
    engine = create_engine(url)
    try:
        now = utc_now()
        with Session(engine) as db:
            centre = make_centre(db, "MIG", "Migration fixture")
            person = make_sevadar(db, centre, 111, "Test", "Sevadar")
            et = EventType(name="Test migration", code="MIGRATION")
            db.add(et)
            db.commit()
            event = Event(name="Test event", centre_id=centre.id, event_type_id=et.id)
            area = SevaArea(
                name="Test area",
                code="MIG",
                depth=1,
                parent_centre_id=centre.id,
                event_type_id=et.id,
            )
            db.add_all([event, area])
            db.commit()
            target = SevaDemand(event_id=event.id, seva_area_id=area.id, required_count=4)
            row = TourEoiSubmission(
                remote_id=new_uuid(),
                form_id=new_uuid(),
                centre_id=centre.id,
                location_slug="melbourne",
                sevadar_id=person.id,
                initials="T.S.",
                match_status="MATCHED",
                external_reference_id="111",
                availability="yes",
                remote_submitted_at=now,
                remote_updated_at=now,
            )
            db.add_all([target, row])
            db.commit()
            plan_id, person_id, sub_id = new_uuid(), person.id, row.id
            dims = dict(event_id=event.id, target_id=target.id, source_centre_id=centre.id)
            old = Table("tour_eoi_allocation", MetaData(), autoload_with=engine)
            db.execute(
                insert(old).values(
                    id=plan_id,
                    **dims,
                    sevadar_id=person_id,
                    submission_id=sub_id,
                    kind="primary",
                    notes="Keep this plan",
                    version=3,
                    created_at=now,
                    updated_at=now,
                )
            )
            db.commit()
        # Exercise this specific transition, not a later migration's downgrade guard.
        command.upgrade(config, "0152_tour_eoi_applicant_plans")
        applicant_table = Table("tour_eoi_allocation", MetaData(), autoload_with=engine)
        plan_query = select(applicant_table).where(applicant_table.c.id == plan_id)
        with Session(engine) as db:
            plan = db.execute(plan_query).one()
            assert (plan.sevadar_id, plan.submission_id, plan.version, plan.notes) == (
                person_id,
                sub_id,
                3,
                "Keep this plan",
            )
            assert plan.person_pinned and plan.identity_hash
            guest_id = new_uuid()
            db.execute(
                insert(applicant_table).values(
                    **dims,
                    id=guest_id,
                    submission_id=new_uuid(),
                    kind="primary",
                    notes="",
                    version=1,
                    created_at=now,
                    updated_at=now,
                )
            )
            db.commit()
            guest_query = select(applicant_table.c.sevadar_id).where(
                applicant_table.c.id == guest_id
            )
            assert db.execute(guest_query).scalar_one() is None
        # Rolling the schema back cannot silently drop or manufacture a person.
        with pytest.raises(RuntimeError, match="without a SIMS person"):
            command.downgrade(config, "0151_tour_eoi_sources")
        with Session(engine) as db:
            assert db.execute(plan_query).one().id == plan_id
    finally:
        engine.dispose()
