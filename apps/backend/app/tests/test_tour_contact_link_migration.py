"""Upgrading existing planner contacts must not link anyone by inference."""

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlmodel import Session

from app.core.database import create_configured_engine
from app.core.time import utc_now
from app.models.base import new_uuid
from app.tests.tour_eoi_support import make_centre, make_sevadar

pytestmark = [pytest.mark.integration, pytest.mark.migration]
OLD = "0154_tour_allocation_contacts"
NEW = "0155_tour_contact_links"


def test_existing_upload_survives_upgrade_without_linking_or_reassigning(tmp_path, monkeypatch):
    db_url = f"sqlite:///{tmp_path / 'review-upgrade.db'}"
    monkeypatch.setenv("DB_URL", db_url)
    config = Config("alembic.ini")
    command.upgrade(config, OLD)
    engine = create_configured_engine(db_url)
    try:
        old = sa.Table("tour_allocation_contact", sa.MetaData(), autoload_with=engine)
        mirror = sa.Table("tour_eoi_submission", sa.MetaData(), autoload_with=engine)
        with Session(engine) as session:
            centre = make_centre(session)
            sevadar = make_sevadar(session, centre, 17, "Test", "Applicant")
            person_id = sevadar.id
            now = utc_now()
            eoi_id = new_uuid()
            session.execute(
                mirror.insert().values(
                    id=eoi_id,
                    created_at=now,
                    updated_at=now,
                    remote_id=new_uuid(),
                    form_id=new_uuid(),
                    centre_id=centre.id,
                    location_slug="adelaide",
                    external_reference_id="0017",
                    match_status="NOT_FOUND",
                    initials="T.A.",
                    access_active=True,
                    availability="yes",
                    remote_submitted_at=now,
                    remote_updated_at=now,
                )
            )
            session.execute(
                old.insert().values(
                    id=new_uuid(),
                    created_at=now,
                    updated_at=now,
                    submission_id=eoi_id,
                    identity_hash="a" * 64,
                    first_name="Test",
                    last_name="Applicant",
                    phone_number="0400000000",
                )
            )
            session.commit()
        command.upgrade(config, NEW)
        table = sa.Table("tour_allocation_contact", sa.MetaData(), autoload_with=engine)
        with engine.begin() as conn:
            row = conn.execute(sa.select(table)).mappings().one()
            assert (row["first_name"], row["phone_number"]) == ("Test", "0400000000")
            assert row["confirmed_sevadar_id"] is row["confirmed_host"] is None
            conn.execute(
                table.update().values(
                    confirmed_host="melbourne",
                    confirmed_sevadar_id=person_id,
                    last_confirmed_person_hash="b" * 64,
                )
            )
            assert not conn.exec_driver_sql("PRAGMA foreign_key_check").all()
        with pytest.raises(RuntimeError, match="backup"):
            command.downgrade(config, OLD)
        with engine.connect() as conn:
            assert conn.scalar(sa.select(table.c.confirmed_sevadar_id)) == person_id
    finally:
        engine.dispose()
