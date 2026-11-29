"""Revision 0137: tour EOI mirror tables, permission seed, the sevadar link that
never blocks deleting a person, and a clean downgrade/upgrade round trip."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic import command, op
from alembic.config import Config
from sqlalchemy import event, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, create_engine

from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.core.time import utc_now
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar
from app.models.tour_eoi import TourEoiSubmission, TourEoiSyncRun
from app.tests.conftest import _run_migrations

pytestmark = [pytest.mark.unit, pytest.mark.migration]

TABLES = {"tour_eoi_submission", "tour_eoi_question", "tour_eoi_sync_run"}


def _engine(db_url: str):
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    return engine


def _shape(db_url: str) -> tuple[set[str], set[tuple[str, str]]]:
    engine = _engine(db_url)
    try:
        with engine.connect() as connection:
            tables = set(inspect(connection).get_table_names()) & TABLES
            links = connection.execute(
                text(
                    "SELECT r.name, p.code FROM role_permission rp "
                    "JOIN role r ON r.id = rp.role_id "
                    "JOIN permission p ON p.id = rp.permission_id "
                    "WHERE p.code LIKE 'tour_eoi.%'"
                )
            ).all()
    finally:
        engine.dispose()
    return tables, {(name, code) for name, code in links}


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


def _refuse_drop_index(*args, **kwargs):
    raise AssertionError("MySQL refuses to drop an index backing a foreign key (error 1553)")


def test_migration_creates_tables_seeds_permissions_and_round_trips(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    db_url = f"sqlite:///{tmp_path / 'tour-eoi-mirror.db'}"
    _run_migrations(db_url)

    expected_links = {
        (Role.NATIONAL_ADMIN.value, "tour_eoi.read"),
        (Role.NATIONAL_ADMIN.value, "tour_eoi.allocate"),
        (Role.NATIONAL_ADMIN.value, "tour_eoi.sync"),
        (Role.NATIONAL_VIEWER.value, "tour_eoi.read"),
        (Role.CENTRE_ADMIN.value, "tour_eoi.read"),
        (Role.CENTRE_ADMIN.value, "tour_eoi.sync"),
        (Role.COORDINATOR.value, "tour_eoi.read"),
        (Role.TOUR_COORDINATOR.value, "tour_eoi.read"),
        (Role.TOUR_COORDINATOR.value, "tour_eoi.allocate"),
        (Role.VIEWER.value, "tour_eoi.read"),
    }
    assert _shape(db_url) == (TABLES, expected_links)

    # Dropping the tables drops their indexes; dropping one alone first breaks MySQL.
    _alembic(db_url, "downgrade", "0138_tour_eoi_mirror")
    with monkeypatch.context() as patch:
        patch.setattr(op, "drop_index", _refuse_drop_index)
        _alembic(db_url, "downgrade", "0136_live_seva_centre_move_guards")
    assert _shape(db_url) == (set(), set())

    _alembic(db_url, "upgrade", "head")
    assert _shape(db_url) == (TABLES, expected_links)


def test_matched_sevadar_can_still_be_deleted(migrated_session: Session):
    centre = Centre(name="Melbourne", code="MEL", state="VIC")
    migrated_session.add(centre)
    migrated_session.flush()
    sangat = Sangat(centre_id=centre.id, first_name="Raj", last_name="Kumar")
    migrated_session.add(sangat)
    migrated_session.flush()
    sevadar = Sevadar(sangat_id=sangat.id, simsv1_sevadar_id=4521)
    migrated_session.add(sevadar)
    migrated_session.flush()
    submission = TourEoiSubmission(
        remote_id="6f1c2a9e-1111-4b7e-9c55-6a0f3c1d2e01",
        centre_id=centre.id,
        form_id="10000000-0000-0000-0000-000000000003",
        external_reference_id="4521",
        initials="R.K.",
        remote_submitted_at=utc_now(),
        remote_updated_at=utc_now(),
        legacy_sevadar_id=4521,
        sevadar_id=sevadar.id,
        match_status="MATCHED",
        answers={"q": True},
    )
    migrated_session.add(submission)
    migrated_session.commit()

    migrated_session.execute(text("DELETE FROM sevadar WHERE id = :id"), {"id": sevadar.id})
    migrated_session.commit()

    migrated_session.expire_all()
    kept = migrated_session.get(TourEoiSubmission, submission.id)
    assert kept is not None
    assert (kept.sevadar_id, kept.legacy_sevadar_id) == (None, 4521)
    assert kept.answers == {"q": True}


def test_constraints_reject_unknown_statuses(migrated_session: Session):
    centre = Centre(name="Melbourne", code="MEL", state="VIC")
    migrated_session.add(centre)
    migrated_session.commit()

    migrated_session.add(
        TourEoiSubmission(
            remote_id="r-1",
            centre_id=centre.id,
            form_id="f",
            external_reference_id="1",
            initials="AB",
            availability="maybe",
            remote_submitted_at=utc_now(),
            remote_updated_at=utc_now(),
            match_status="MATCHED",
        )
    )
    with pytest.raises(IntegrityError):
        migrated_session.commit()
    migrated_session.rollback()

    migrated_session.add(
        TourEoiSyncRun(trigger="SCHEDULED", status="RUNNING", started_at=utc_now())
    )
    with pytest.raises(IntegrityError):
        migrated_session.commit()
    migrated_session.rollback()
