"""Tour EOI scheduling: due/backoff maths and the ``tour-eoi-sync`` CLI command the
systemd timer runs."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlmodel import Session, SQLModel, select

from app.cli import _run_tour_eoi_sync, build_parser, main
from app.core.time import utc_now
from app.models.centre import Centre
from app.models.tour_eoi import TourEoiSubmission, TourEoiSyncRun
from app.services import tour_eoi_sync
from app.services.tour_eoi_schedule import is_due, next_due_at
from app.tests.tour_eoi_support import (
    configure,
    fixture_payload,
    make_centre,
    route_fetch_through,
    run_lock_held_by_another_process,
    run_lock_held_elsewhere,
    run_lock_is_free,
    transport_for,
)

pytestmark = pytest.mark.unit

NOW = datetime(2026, 10, 8, 12, 0, 0, tzinfo=UTC)


def ago(minutes: float) -> datetime:
    return NOW - timedelta(minutes=minutes)


# ---------------------------------------------------------------------------
# is_due / next_due_at
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "last_success, last_attempt, failures, interval, due",
    [
        (None, None, 0, 180, True),  # never ran
        (ago(179), ago(179), 0, 180, False),  # success within the interval
        (ago(180), ago(180), 0, 180, True),  # exactly one interval later
        (ago(500), ago(500), 0, 180, True),
        # Failures back off 30, 60, 120 … minutes from the last attempt.
        (None, ago(29), 1, 180, False),
        (None, ago(30), 1, 180, True),
        (None, ago(59), 2, 180, False),
        (None, ago(60), 2, 180, True),
        (None, ago(119), 3, 180, False),
        (None, ago(120), 3, 180, True),
        # ...capped at the interval.
        (None, ago(179), 6, 180, False),
        (None, ago(180), 6, 180, True),
        (None, ago(59), 50, 60, False),
        (None, ago(60), 50, 60, True),
        (None, ago(14), 3, 15, False),
        (None, ago(15), 3, 15, True),
        # Both rules must allow it.
        (ago(400), ago(10), 1, 180, False),
        (ago(400), ago(31), 1, 180, True),
        (ago(100), ago(90), 1, 180, False),  # backoff passed but success is recent
    ],
)
def test_is_due(last_success, last_attempt, failures, interval, due):
    assert is_due(NOW, last_success, last_attempt, failures, interval) is due


def test_next_due_at():
    assert next_due_at(NOW, None, None, 0, 180) == NOW
    assert next_due_at(NOW, ago(60), ago(60), 0, 180) == NOW + timedelta(minutes=120)
    assert next_due_at(NOW, ago(500), ago(500), 0, 180) == NOW  # overdue -> now
    assert next_due_at(NOW, None, ago(10), 1, 180) == NOW + timedelta(minutes=20)
    assert next_due_at(NOW, None, ago(10), 3, 180) == NOW + timedelta(minutes=110)
    assert next_due_at(NOW, ago(170), ago(5), 2, 180) == NOW + timedelta(minutes=55)
    assert next_due_at(NOW, ago(100), ago(5), 1, 180) == NOW + timedelta(minutes=80)


# ---------------------------------------------------------------------------
# tour-eoi-sync command
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _configured(monkeypatch):
    configure(monkeypatch, enabled=True)
    route_fetch_through(monkeypatch, transport_for(fixture_payload()))


def _runs(session: Session) -> list[TourEoiSyncRun]:
    session.expire_all()
    return list(session.exec(select(TourEoiSyncRun)).all())


def test_parser_accepts_force():
    assert build_parser().parse_args(["tour-eoi-sync"]).force is False
    assert build_parser().parse_args(["tour-eoi-sync", "--force"]).force is True


def test_unconfigured_is_skipped_even_when_forced(session, monkeypatch):
    make_centre(session)
    configure(monkeypatch, key="", enabled=True)
    for force in (False, True):
        outcome = _run_tour_eoi_sync(session, force=force)
        assert outcome == "tour-eoi sync: skipped (integration is not configured)"
    assert _runs(session) == []


def test_disabled_is_skipped_unless_forced(session, monkeypatch):
    make_centre(session)
    configure(monkeypatch, enabled=False)
    assert _run_tour_eoi_sync(session, force=False) == (
        "tour-eoi sync: skipped (scheduled sync is disabled)"
    )
    assert _runs(session) == []

    outcome = _run_tour_eoi_sync(session, force=True)

    assert outcome == "tour-eoi sync: SUCCEEDED fetched=5 created=5 updated=0 removed=0"
    (run,) = _runs(session)
    assert (run.trigger, run.triggered_by) == ("SCHEDULED", None)


def test_due_sync_runs_then_waits_for_the_interval(session):
    make_centre(session)
    assert _run_tour_eoi_sync(session, force=False) == (
        "tour-eoi sync: SUCCEEDED fetched=5 created=5 updated=0 removed=0"
    )
    assert len(session.exec(select(TourEoiSubmission)).all()) == 5

    outcome = _run_tour_eoi_sync(session, force=False)

    (run,) = _runs(session)
    due = (run.finished_at + timedelta(minutes=180)).replace(microsecond=0, tzinfo=None)
    assert outcome == f"tour-eoi sync: skipped (not due until {due.isoformat()}Z)"
    # --force ignores the interval.
    assert _run_tour_eoi_sync(session, force=True).startswith("tour-eoi sync: SUCCEEDED")
    assert len(_runs(session)) == 2


def test_failed_run_is_reported_and_backs_off(session, monkeypatch):
    make_centre(session)
    route_fetch_through(monkeypatch, transport_for({"detail": "Invalid API key"}, 401))

    outcome = _run_tour_eoi_sync(session, force=False)

    assert outcome == "tour-eoi sync: FAILED tour-eoi returned HTTP 401: Invalid API key"
    assert _run_tour_eoi_sync(session, force=False).startswith(
        "tour-eoi sync: skipped (not due until"
    )
    (run,) = _runs(session)
    assert run.status == "FAILED"


def test_removal_guard_warning_is_reported(session):
    centre = make_centre(session)
    for n in range(12):
        session.add(
            TourEoiSubmission(
                remote_id=f"old-{n}",
                centre_id=centre.id,
                form_id="f",
                external_reference_id=str(n),
                initials="AB",
                remote_submitted_at=utc_now(),
                remote_updated_at=utc_now(),
                match_status="NOT_FOUND",
            )
        )
    session.commit()

    outcome = _run_tour_eoi_sync(session, force=True)

    assert outcome == (
        "tour-eoi sync: SUCCEEDED fetched=5 created=5 updated=0 removed=0 "
        "(Skipped removing 12 rows: snapshot looked incomplete)"
    )


def test_running_sync_is_skipped(session):
    make_centre(session)
    assert tour_eoi_sync._LOCK.acquire(blocking=False)
    try:
        outcome = _run_tour_eoi_sync(session, force=True)
    finally:
        tour_eoi_sync._LOCK.release()
    assert outcome == "tour-eoi sync: skipped (a sync is already running)"
    assert _runs(session) == []


def _file_database(tmp_path: Path, *, with_tables: bool) -> str:
    db_url = f"sqlite:///{tmp_path / 'tour-eoi-cli.db'}"
    engine = create_engine(db_url)
    try:
        if with_tables:
            SQLModel.metadata.create_all(engine)
            with Session(engine) as session:
                session.add(Centre(name="Melbourne", code="MEL", state="VIC"))
                session.commit()
        else:
            with engine.connect():
                pass
    finally:
        engine.dispose()
    return db_url


def test_command_prints_one_line_and_exits_zero(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DB_URL", _file_database(tmp_path, with_tables=True))

    assert main(["tour-eoi-sync"]) == 0
    assert capsys.readouterr().out == (
        "tour-eoi sync: SUCCEEDED fetched=5 created=5 updated=0 removed=0\n"
    )
    assert run_lock_is_free()

    route_fetch_through(monkeypatch, transport_for({}, status_code=503))
    assert main(["tour-eoi-sync", "--force"]) == 0
    assert capsys.readouterr().out == "tour-eoi sync: FAILED tour-eoi returned HTTP 503\n"
    assert run_lock_is_free()


@pytest.mark.regression
@pytest.mark.parametrize(
    "held_by", [run_lock_held_elsewhere, run_lock_held_by_another_process], ids=["fd", "process"]
)
def test_command_skips_while_another_process_runs_a_sync(tmp_path, monkeypatch, capsys, held_by):
    db_url = _file_database(tmp_path, with_tables=True)
    monkeypatch.setenv("DB_URL", db_url)

    with held_by():
        assert main(["tour-eoi-sync", "--force"]) == 0

    assert capsys.readouterr().out == "tour-eoi sync: skipped (a sync is already running)\n"
    engine = create_engine(db_url)
    try:
        with Session(engine) as db:
            assert db.exec(select(TourEoiSyncRun)).all() == []
    finally:
        engine.dispose()


def test_command_exits_non_zero_on_unexpected_errors(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DB_URL", _file_database(tmp_path, with_tables=False))

    assert main(["tour-eoi-sync"]) == 1
    assert capsys.readouterr().out == "FAIL: tour-eoi sync errored (OperationalError)\n"
