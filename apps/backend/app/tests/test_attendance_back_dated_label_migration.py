"""Migration 0172: saved manual rows get "Backdated" by the earlier-day rule."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from types import ModuleType

import pytest
from alembic import command
from alembic.config import Config
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine, text

BEFORE = "0171_todays_count_permission"
AFTER = "0172_attendance_back_dated_label"
REVISION_FILE = Path(__file__).resolve().parents[1] / "alembic" / "versions" / f"{AFTER}.py"

# Perth is UTC+8 all year. Brisbane (from the state, empty stored zone) is UTC+10.
PERTH = "c-perth"
QLD = "c-qld"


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


def _revision() -> ModuleType:
    spec = importlib.util.spec_from_file_location("revision_0172", REVISION_FILE)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load revision: {REVISION_FILE}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _centres(conn) -> None:
    conn.execute(
        text(
            "INSERT INTO centre (id, name, code, state, timezone, created_at, updated_at) VALUES "
            "(:p, 'Perth', 'PER', 'WA', 'Australia/Perth', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP), "
            "(:q, 'Brisbane', 'BNE', 'QLD', '', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        ),
        {"p": PERTH, "q": QLD},
    )


def _row(
    conn,
    row_id: str,
    *,
    day: str,
    recorded: str,
    centre: str = PERTH,
    source: str = "MANUAL",
    corrects: str | None = None,
    flagged: bool = False,
    deleted: bool = False,
) -> None:
    conn.execute(
        text(
            "INSERT INTO sevadar_attendance (id, sevadar_id, centre_id, business_day, "
            "start_time, event_time, source, capture_method, provenance_confidence, "
            "recorded_at, corrects_attendance_id, back_dated, deleted_at, created_at, "
            "updated_at) VALUES (:id, :id, :centre, :day, :start, :start, :source, :method, "
            "'CONFIRMED', :recorded, :corrects, :flagged, :deleted, CURRENT_TIMESTAMP, "
            "CURRENT_TIMESTAMP)"
        ),
        {
            "id": row_id,
            "centre": centre,
            "day": day,
            "start": f"{day} 02:00:00",
            "source": source,
            "method": "CARD_SCAN" if source == "QR" else "MANUAL_ENTRY",
            "recorded": recorded,
            "corrects": corrects,
            "flagged": int(flagged),
            "deleted": recorded if deleted else None,
        },
    )


def _queued(conn, attendance_id: str, *, day: str, days_back: int) -> None:
    conn.execute(
        text(
            "INSERT INTO attendance_review_entry (id, created_at, updated_at, centre_id, "
            "sevadar_id, start_time, event_time, business_day, days_back, limit_days, "
            "back_dated, over_daily_cap, daily_count, daily_cap, route, status, "
            "requested_by, requested_at, row_version, attendance_id) VALUES (:id, "
            "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, :centre, 's1', :start, :start, :day, :back, "
            "10, 0, 1, 10, 10, 'QUEUED', 'APPROVED', 'u1', CURRENT_TIMESTAMP, 2, :att)"
        ),
        {
            "id": f"entry-{attendance_id}",
            "centre": PERTH,
            "start": f"{day} 02:00:00",
            "day": day,
            "back": days_back,
            "att": attendance_id,
        },
    )


def _seed(conn) -> None:
    _centres(conn)
    # Saved at 10:00 Perth on 10 Nov.
    _row(conn, "same-day", day="2026-11-10", recorded="2026-11-10 02:00:00")
    _row(conn, "day-before", day="2026-11-09", recorded="2026-11-10 02:00:00")
    # 23:30 Perth on 10 Nov, and 00:30 Perth on 11 Nov (still 10 Nov in UTC).
    _row(conn, "late-evening", day="2026-11-10", recorded="2026-11-10 15:30:00")
    _row(conn, "after-midnight", day="2026-11-10", recorded="2026-11-10 16:30:00")
    # Brisbane from the state: 13:30 UTC is 23:30 on 10 Nov (Melbourne would be 11 Nov).
    _row(conn, "state-zone", day="2026-11-10", recorded="2026-11-10 13:30:00", centre=QLD)
    _row(conn, "old-flag", day="2026-10-01", recorded="2026-11-10 02:00:00", flagged=True)
    # Approved two days after sending: sent for the same day, and sent 3 days late.
    _row(conn, "queued-today", day="2026-11-10", recorded="2026-11-12 02:00:00")
    _queued(conn, "queued-today", day="2026-11-10", days_back=0)
    _row(conn, "queued-late", day="2026-11-05", recorded="2026-11-12 02:00:00")
    _queued(conn, "queued-late", day="2026-11-05", days_back=3)
    # A backdated entry corrected twice; the first two rows are superseded.
    _row(conn, "chain-1", day="2026-11-01", recorded="2026-11-10 02:00:00", deleted=True)
    _row(
        conn,
        "chain-2",
        day="2026-11-11",
        recorded="2026-11-11 02:00:00",
        corrects="chain-1",
        deleted=True,
    )
    _row(conn, "chain-3", day="2026-11-11", recorded="2026-11-12 02:00:00", corrects="chain-2")
    # A same-day entry moved a week back by a correction.
    _row(conn, "moved-from", day="2026-11-10", recorded="2026-11-10 02:00:00", deleted=True)
    _row(conn, "moved-to", day="2026-11-03", recorded="2026-11-10 03:00:00", corrects="moved-from")
    # A card scan corrected a week later.
    _row(conn, "scan", day="2026-11-01", recorded="2026-11-01 02:00:00", source="QR", deleted=True)
    _row(conn, "scan-fix", day="2026-11-01", recorded="2026-11-08 02:00:00", corrects="scan")
    # Imports and v1 rows are never labelled, whatever their dates.
    _row(conn, "import", day="2026-10-01", recorded="2026-11-10 02:00:00", source="IMPORT")
    _row(conn, "legacy", day="2026-10-01", recorded="2026-11-10 02:00:00", source="LEGACY")
    # Stored labels that the rule removes.
    _row(conn, "same-day-flagged", day="2026-11-10", recorded="2026-11-10 02:00:00", flagged=True)
    _row(
        conn, "scan-2", day="2026-11-02", recorded="2026-11-02 02:00:00", source="QR", deleted=True
    )
    _row(
        conn,
        "scan-2-fix",
        day="2026-11-02",
        recorded="2026-11-08 02:00:00",
        corrects="scan-2",
        flagged=True,
    )
    # An import row corrected to an earlier day.
    _row(
        conn,
        "import-2",
        day="2026-11-01",
        recorded="2026-11-05 02:00:00",
        source="IMPORT",
        deleted=True,
    )
    _row(
        conn, "import-2-fix", day="2026-10-20", recorded="2026-11-08 02:00:00", corrects="import-2"
    )
    # A voided earlier-day entry, not replaced by any correction.
    _row(conn, "voided", day="2026-11-09", recorded="2026-11-10 02:00:00", deleted=True)
    # A correction whose first row is missing keeps its stored value.
    _row(
        conn,
        "orphan-fix",
        day="2026-11-10",
        recorded="2026-11-10 02:00:00",
        corrects="gone",
        flagged=True,
    )


EXPECTED = {
    "same-day": 0,
    "day-before": 1,
    "late-evening": 0,
    "after-midnight": 1,
    "state-zone": 0,
    "old-flag": 1,
    "queued-today": 0,
    "queued-late": 1,
    "chain-1": 1,
    "chain-2": 1,
    "chain-3": 1,
    "moved-from": 0,
    "moved-to": 0,
    "scan": 0,
    "scan-fix": 0,
    "import": 0,
    "legacy": 0,
    "same-day-flagged": 0,
    "scan-2": 0,
    "scan-2-fix": 0,
    "import-2": 0,
    "import-2-fix": 0,
    "voided": 1,
    "orphan-fix": 1,
}


def _flags(conn) -> dict[str, int]:
    rows = conn.execute(text("SELECT id, back_dated FROM sevadar_attendance")).all()
    return {row[0]: int(row[1]) for row in rows}


@pytest.mark.integration
def test_upgrade_labels_saved_manual_rows_and_downgrade_keeps_them(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'backdated.db'}"
    _alembic(db_url, "upgrade", BEFORE)
    engine = create_engine(db_url)
    try:
        with engine.begin() as conn:
            _seed(conn)

        _alembic(db_url, "upgrade", AFTER)
        with engine.connect() as conn:
            assert _flags(conn) == EXPECTED

        _alembic(db_url, "downgrade", BEFORE)
        with engine.connect() as conn:
            assert _flags(conn) == EXPECTED
    finally:
        engine.dispose()


@pytest.mark.integration
def test_upgrade_reads_and_writes_across_pages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_url = f"sqlite:///{tmp_path / 'paged.db'}"
    _alembic(db_url, "upgrade", BEFORE)
    revision = _revision()
    # Two rows a page, so the reads and the updates each span several pages.
    monkeypatch.setattr(revision, "PAGE", 2)
    engine = create_engine(db_url)
    try:
        with engine.begin() as conn:
            _seed(conn)
        with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
            revision.upgrade()
        with engine.connect() as conn:
            assert _flags(conn) == EXPECTED
    finally:
        engine.dispose()


@pytest.mark.integration
def test_upgrade_stops_on_a_correction_loop(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'loop.db'}"
    _alembic(db_url, "upgrade", BEFORE)
    engine = create_engine(db_url)
    try:
        with engine.begin() as conn:
            _centres(conn)
            _row(
                conn, "loop-a", day="2026-11-09", recorded="2026-11-10 02:00:00", corrects="loop-b"
            )
            _row(
                conn, "loop-b", day="2026-11-09", recorded="2026-11-10 02:00:00", corrects="loop-a"
            )

        with pytest.raises(RuntimeError, match="Correction chain from loop-"):
            _alembic(db_url, "upgrade", AFTER)
        with engine.connect() as conn:
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == BEFORE
            assert _flags(conn) == {"loop-a": 0, "loop-b": 0}
    finally:
        engine.dispose()
