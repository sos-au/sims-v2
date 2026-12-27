"""Focused tests for timezone-safe legacy attendance migration."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from app.legacy_migration.context import MigrationContext, source_to_target_id
from app.legacy_migration.manifest import build_media_manifest, media_manifest_digest
from app.legacy_migration.mappings import source_identity_for
from app.legacy_migration.runner import run_migration
from app.legacy_migration.source import SourceConfig, build_source_manifest
from app.legacy_migration.stages.attendance import (
    _ATTENDANCE_COLUMNS,
    _attendance_projection,
    _attendance_target_values,
    _effective_seva_scope,
    _legacy_capture_method,
    _load_target_centres,
    _reconcile_projection,
    _sangat_count,
    _sangat_projection,
    _source_timezone,
    _utc_timestamp,
    attendance_decision_issues,
    migrate_attendance,
    reconcile_attendance,
)
from app.legacy_migration.stages.reference import _centre_state_timezone
from app.legacy_migration.types import MigrationIssue, RunStatus, SourceRef, issue_id_for
from app.models.attendance import AttendanceCaptureMethod, SevadarAttendance
from app.models.centre import Centre
from app.models.sangat_attendance import SangatAttendance
from app.models.sevadar import Sevadar
from tests.helpers.legacy_database import build_legacy_database

pytestmark = [pytest.mark.unit, pytest.mark.migration]


def test_reviewed_seva_scope_decision_redirects_attendance_relationships() -> None:
    seva = {"id": 17, "centre_id": 8, "assigned_team_id": 3}
    decisions = (
        {
            "source_table": "sevamgmt_seva",
            "source_primary_key": 17,
            "resolution": "MIGRATE",
            "selected_centre_id": 9,
            "selected_area_id": 4,
        },
    )
    assert _effective_seva_scope(seva, decisions) == (9, 4)
    deactivation = (dict(decisions[0], resolution="DEACTIVATE"),)
    assert _effective_seva_scope(seva, deactivation) == (9, 4)
    target_area = "123e4567-e89b-12d3-a456-426614174000"
    uuid_decision = (dict(decisions[0], selected_area_id=target_area),)
    assert _effective_seva_scope(seva, uuid_decision) == (9, target_area)
    target_centre = "123e4567-e89b-12d3-a456-426614174001"
    centre_uuid_decision = (dict(decisions[0], selected_centre_id=target_centre),)
    assert _effective_seva_scope(seva, centre_uuid_decision) == (target_centre, 4)
    scope_issue_id = issue_id_for(
        "SEVA_SCOPE_CONFLICT",
        "sevamgmt_seva",
        seva["id"],
        SourceRef.from_row("sevamgmt_seva", seva["id"], seva).source_row_hash,
    )
    issue_only_decision = dict(decisions[0], issue_id=scope_issue_id)
    issue_only_decision.pop("source_table")
    issue_only_decision.pop("source_primary_key")
    assert _effective_seva_scope(seva, (issue_only_decision,)) == (9, 4)


def test_integer_audit_actors_normalise_in_both_projections() -> None:
    actor_id = str(source_to_target_id("legacy-django", "configmgmt_sotsuser", 42))
    centre = SimpleNamespace(timezone="Australia/Melbourne")
    attendance = _attendance_projection(
        {
            "id": 1,
            "scheduled_time": None,
            "start_time": None,
            "end_time": None,
            "created_dttm": "2024-01-01T00:00:00",
            "updated_dttm": "2024-01-01T00:00:00",
            "created_by": 42,
            "updated_by": 42,
        },
        {"id": 7, "sevadar_id": 600, "centre_id": 8},
        centre,
        None,
        "legacy-django",
        import_runs={},
    )
    sangat = _sangat_projection(
        {
            "id": 2,
            "event_date": "2024-01-01",
            "cars": 0,
            "adults_main_hall": 0,
            "adults_family_area": 0,
            "children_family_area": 0,
            "children_lwr_story_time": 0,
            "children_life_talk": 0,
            "sangat_in_buses": 0,
            "comments": None,
            "created_dttm": "2024-01-01T00:00:00",
            "updated_dttm": "2024-01-01T00:00:00",
            "created_by": 42,
            "updated_by": 42,
        },
        {"centre_id": 8},
        "legacy-django",
    )
    assert attendance["created_by"] == actor_id
    assert attendance["updated_by"] == actor_id
    assert sangat["created_by"] == actor_id
    assert sangat["updated_by"] == actor_id


def test_real_session_model_queries_return_scalars() -> None:
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine, tables=[Centre.__table__, SevadarAttendance.__table__])
    with Session(engine) as session:
        session.add(Centre(name="Queensland", code="QLD", timezone="Australia/Brisbane"))
        session.commit()
        centres = _load_target_centres(session)
        assert len(centres) == 1
        result = _reconcile_projection(
            iter(()),
            session,
            "sevadar_attendance",
            "attandancemgmt_attendance",
            _ATTENDANCE_COLUMNS,
            "legacy-django",
            label="sevadar",
        )
        assert result[-1] == 0
    engine.dispose()


def test_reconciliation_uses_deterministic_target_id() -> None:
    target_id = str(source_to_target_id("legacy-django", "attandancemgmt_attendance", 1))
    source_row = {column: None for column in _ATTENDANCE_COLUMNS}
    source_row["id"] = target_id
    target = SimpleNamespace(**source_row)

    class _ProjectionSession:
        def __init__(self) -> None:
            self.calls = 0

        def exec(self, query):
            self.calls += 1
            if self.calls == 1:
                assert target_id in next(iter(query.compile().params.values()))
                return SimpleNamespace(all=lambda: [target])
            return SimpleNamespace(one=lambda: 1)

    result = _reconcile_projection(
        iter([(1, source_row)]),
        _ProjectionSession(),
        "sevadar_attendance",
        "attandancemgmt_attendance",
        _ATTENDANCE_COLUMNS,
        "legacy-django",
        label="sevadar",
    )
    assert result[2:5] == (1, 1, 1)
    assert result[0] == result[1]


def test_sangat_count_rejects_fractional_and_negative_values() -> None:
    with pytest.raises(ValueError):
        _sangat_count(1.5, "cars")
    with pytest.raises(ValueError):
        _sangat_count(-1, "cars")
    with pytest.raises(ValueError):
        _sangat_count(2**63, "cars")


def test_explicit_offset_is_preserved() -> None:
    value = _utc_timestamp("2024-01-01T12:00:00+11:00")
    assert value == datetime(2024, 1, 1, 1, 0, tzinfo=UTC)


def test_source_centre_timezone_uses_validated_state() -> None:
    source = _attendance_source()
    source.execute("INSERT INTO configmgmt_centre VALUES (8, 80)")
    source.execute("INSERT INTO configmgmt_address VALUES (80, 'QLD')")
    assert _source_timezone(source, 8).key == "Australia/Brisbane"
    source.close()


def test_reference_centre_persists_source_state_timezone() -> None:
    source = sqlite3.connect(":memory:")
    source.execute(
        "CREATE TABLE configmgmt_address (address_id INTEGER PRIMARY KEY, state_id TEXT)"
    )
    source.execute("INSERT INTO configmgmt_address VALUES (80, 'QLD')")
    state, timezone = _centre_state_timezone(source, 80)
    assert state.value == "QLD"
    assert timezone == "Australia/Brisbane"
    source.close()


def test_malformed_timestamp_is_reported_by_preflight() -> None:
    source = _attendance_source()
    source.execute("INSERT INTO sevamgmt_seva VALUES (999, 600, 8, NULL)")
    source.execute("INSERT INTO configmgmt_centre VALUES (8, 80)")
    source.execute("INSERT INTO configmgmt_address VALUES (80, 'VIC')")
    source.execute("UPDATE attandancemgmt_attendance SET start_time = 'not-a-timestamp'")
    issues = attendance_decision_issues(source)
    assert any(issue.kind == "ATTENDANCE_MAPPING_INVALID" for issue in issues)
    source.close()


def test_reversed_attendance_window_is_kept() -> None:
    values = {
        "id": 1,
        "scheduled_time": None,
        "start_time": "2024-01-02T04:30:00",
        "end_time": "2024-01-02T04:00:00",
        "created_dttm": "2024-01-01T00:00:00",
        "updated_dttm": "2024-01-01T00:00:00",
        "seva_id": 77,
    }
    projection = _attendance_projection(
        values,
        {"id": 77, "sevadar_id": 600, "centre_id": 8},
        SimpleNamespace(timezone="Australia/Melbourne"),
        None,
        "legacy-django",
        import_runs={},
    )
    assert projection["start_time"] == datetime(2024, 1, 2, 4, 30, tzinfo=UTC)
    assert projection["end_time"] == datetime(2024, 1, 2, 4, 0, tzinfo=UTC)
    assert projection["event_end_time"] == projection["end_time"]
    assert projection["manual_reason"] is None


def test_valid_attendance_target_values_include_audit_timestamps(tmp_path) -> None:
    values = {
        "id": 1,
        "scheduled_time": "2024-01-02T04:00:00",
        "start_time": "2024-01-02T04:30:00",
        "end_time": "2024-01-02T05:00:00",
        "created_dttm": "2024-01-01T00:00:00",
        "updated_dttm": "2024-01-01T00:00:00",
        "seva_id": 77,
        "created_by": "u",
        "updated_by": "u",
    }
    context = MigrationContext("legacy-django", _FakeSession(), tmp_path, None)
    result = _attendance_target_values(
        context,
        values,
        {"id": 77, "sevadar_id": 600, "centre_id": 8},
        SimpleNamespace(timezone="Australia/Melbourne"),
        None,
        ZoneInfo("Australia/Melbourne"),
        import_runs={},
    )
    assert result["created_at"] == datetime(2024, 1, 1, tzinfo=UTC)


class _FakeSession:
    def __init__(self) -> None:
        self.added: list[object] = []

    @contextmanager
    def begin(self):
        yield self

    def exec(self, _query):
        return SimpleNamespace(all=lambda: [])

    def get(self, _model, _key):
        return None

    def add(self, value):
        self.added.append(value)

    def flush(self):
        return None

    def rollback(self):
        return None


class _TransactionalSession(_FakeSession):
    def __init__(self) -> None:
        super().__init__()
        self.in_transaction = False

    @contextmanager
    def begin(self):
        assert not self.in_transaction
        self.in_transaction = True
        try:
            yield self
        finally:
            self.in_transaction = False

    def exec(self, _query):
        assert self.in_transaction
        return SimpleNamespace(all=lambda: [])


class _ReconcileSession:
    def __init__(self, centre) -> None:
        self.centre = centre

    def exec(self, _query):
        return SimpleNamespace(
            all=lambda: [self.centre],
            first=lambda: None,
            one=lambda: 0,
        )


class _SangatSession(_FakeSession):
    def __init__(self, centre) -> None:
        super().__init__()
        self.centre = centre

    def exec(self, _query):
        return SimpleNamespace(all=lambda: [self.centre], first=lambda: None)


class _RecordingCursor:
    def __init__(self, cursor, calls: list[int]) -> None:
        self.cursor = cursor
        self.calls = calls

    def fetchmany(self, size=-1):
        self.calls.append(size)
        return self.cursor.fetchmany(size)


class _RecordingConnection:
    def __init__(self, connection, calls: list[int]) -> None:
        self.connection = connection
        self.calls = calls

    def execute(self, query, parameters=()):
        return _RecordingCursor(self.connection.execute(query, parameters), self.calls)


class _CheckingLedger:
    def __init__(self) -> None:
        self.entries = []

    def add_entry(self, entry) -> None:
        if entry.disposition.name == "QUARANTINED":
            assert entry.archive_ref is None
        self.entries.append(entry)


def _attendance_source(row_count: int = 1) -> sqlite3.Connection:
    source = sqlite3.connect(":memory:")
    source.row_factory = sqlite3.Row
    source.executescript(
        """CREATE TABLE attandancemgmt_attendance (
            id INTEGER PRIMARY KEY, created_by TEXT, updated_by TEXT,
            scheduled_time TEXT, start_time TEXT, end_time TEXT,
            created_dttm TEXT, updated_dttm TEXT, seva_id INTEGER
        );
        CREATE TABLE attandancemgmt_sangat_attendance (
            id INTEGER PRIMARY KEY, created_by TEXT, created_dttm TEXT, updated_by TEXT,
            updated_dttm TEXT, event_date TEXT, cars INTEGER, adults_main_hall INTEGER,
            adults_family_area INTEGER, children_family_area INTEGER,
            children_lwr_story_time INTEGER, children_life_talk INTEGER, event_id INTEGER,
            sangat_in_buses INTEGER, comments TEXT
        );
        CREATE TABLE sevamgmt_seva (
            id INTEGER PRIMARY KEY, sevadar_id INTEGER, centre_id INTEGER, assigned_team_id INTEGER
        );
        CREATE TABLE sevamgmt_event (
            id INTEGER PRIMARY KEY, centre_id INTEGER
        );
        CREATE TABLE sevamgmt_seva_area_detail (
            id INTEGER PRIMARY KEY, seva_area_id TEXT
        );
        CREATE TABLE configmgmt_centre (
            centre_id INTEGER PRIMARY KEY, centre_address_id INTEGER
        );
        CREATE TABLE configmgmt_address (
            address_id INTEGER PRIMARY KEY, state_id TEXT
        );
        CREATE TABLE configmgmt_dataimport (
            id INTEGER PRIMARY KEY, created_by TEXT, created_dttm TEXT,
            updated_by TEXT, updated_dttm TEXT
        )"""
    )
    source.executemany(
        "INSERT INTO attandancemgmt_attendance "
        "VALUES (?, 'u', 'u', ?, ?, NULL, '2024-01-01T00:00:00', "
        "'2024-01-01T00:00:00', 999)",
        [
            (index, "2024-04-07T04:30:00", "2024-04-07T04:30:00")
            for index in range(1, row_count + 1)
        ],
    )
    source.commit()
    return source


class _AttendanceSession(_FakeSession):
    def __init__(self, centre) -> None:
        super().__init__()
        self.centre = centre

    def exec(self, _query):
        return SimpleNamespace(all=lambda: [self.centre], first=lambda: None)

    def get(self, model, key):
        if model is Sevadar:
            return SimpleNamespace(id=key)
        return None


def test_individual_attendance_row_is_added(tmp_path) -> None:
    source = _attendance_source()
    source.execute("INSERT INTO sevamgmt_seva VALUES (999, 600, 8, NULL)")
    source.execute("INSERT INTO configmgmt_centre VALUES (8, 80)")
    source.execute("INSERT INTO configmgmt_address VALUES (80, 'VIC')")
    centre = SimpleNamespace(
        id=source_to_target_id("legacy-django", "configmgmt_centre", 8),
        timezone="Australia/Melbourne",
    )
    session = _AttendanceSession(centre)
    result = migrate_attendance(
        MigrationContext("legacy-django", session, tmp_path, None), source, batch_size=1
    )
    assert result.status is RunStatus.SUCCEEDED
    assert len(session.added) == 1
    assert isinstance(session.added[0], SevadarAttendance)
    source.close()


def test_missing_relationships_block_stage(tmp_path) -> None:
    source = _attendance_source()
    calls: list[int] = []
    context = MigrationContext("legacy-django", _FakeSession(), tmp_path, None)
    result = migrate_attendance(context, _RecordingConnection(source, calls), batch_size=1)
    assert result.status is RunStatus.BLOCKED
    assert context.issues
    source.close()


def test_source_lookup_errors_fail_stage(tmp_path) -> None:
    source = sqlite3.connect(":memory:")
    context = MigrationContext("legacy-django", _FakeSession(), tmp_path, None)
    result = migrate_attendance(context, source, batch_size=1)
    assert result.status is RunStatus.FAILED
    assert "no such table" in (result.error or "")
    source.close()


def test_target_centre_lookup_runs_inside_transaction(tmp_path) -> None:
    source = _attendance_source()
    session = _TransactionalSession()
    context = MigrationContext("legacy-django", session, tmp_path, None)
    result = migrate_attendance(context, _RecordingConnection(source, []), batch_size=1)
    assert result.status is RunStatus.BLOCKED
    source.close()


def test_quarantined_relationship_has_no_archive_ref(tmp_path) -> None:
    source = _attendance_source()
    calls: list[int] = []
    ledger = _CheckingLedger()
    context = MigrationContext("legacy-django", _FakeSession(), tmp_path, ledger)
    result = migrate_attendance(context, _RecordingConnection(source, calls), batch_size=1)
    assert result.status is RunStatus.BLOCKED
    assert ledger.entries
    source.close()


def test_reconciliation_skips_row_without_centre_timezone(tmp_path) -> None:
    source = _attendance_source()
    source.execute("INSERT INTO sevamgmt_seva VALUES (999, 600, 8, NULL)")
    centre = SimpleNamespace(
        id=source_to_target_id("legacy-django", "configmgmt_centre", 8),
        timezone="Australia/Melbourne",
    )
    result = reconcile_attendance(source, _ReconcileSession(centre), batch_size=1)
    assert result["ok"] is True
    assert result["sevadar_source_rows"] == 0
    source.close()


def test_reconciliation_skips_malformed_sangat_row(tmp_path) -> None:
    source = _attendance_source()
    source.execute("INSERT INTO sevamgmt_event VALUES (44, 8)")
    source.execute(
        "INSERT INTO attandancemgmt_sangat_attendance VALUES "
        "(1, 'u', '2024-01-01T00:00:00', 'u', '2024-01-01T00:00:00', "
        "'not-a-date', 1, 1, 1, 1, 1, 1, 44, 1, NULL)"
    )
    centre = SimpleNamespace(
        id=source_to_target_id("legacy-django", "configmgmt_centre", 8),
        timezone="Australia/Melbourne",
    )
    result = reconcile_attendance(source, _ReconcileSession(centre), batch_size=1)
    assert result["ok"] is True
    assert result["sangat_source_rows"] == 0
    source.close()


def test_attendance_source_batches_are_bounded(tmp_path) -> None:
    source = _attendance_source(row_count=2)
    calls: list[int] = []
    context = MigrationContext("legacy-django", _FakeSession(), tmp_path, None)
    migrate_attendance(context, _RecordingConnection(source, calls), batch_size=1)
    assert calls and max(calls) == 1
    source.close()


def test_duplicate_sangat_centre_date_is_quarantined(tmp_path) -> None:
    source = _attendance_source()
    source.execute("INSERT INTO sevamgmt_event VALUES (44, 8)")
    rows = [
        (
            1,
            "u",
            "2024-01-01T00:00:00",
            "u",
            "2024-01-01T00:00:00",
            "2024-01-07",
            1,
            1,
            1,
            1,
            1,
            1,
            44,
            1,
            None,
        ),
        (
            2,
            "u",
            "2024-01-01T00:00:00",
            "u",
            "2024-01-01T00:00:00",
            "2024-01-07",
            2,
            2,
            2,
            2,
            2,
            2,
            44,
            2,
            None,
        ),
    ]
    source.executemany(
        "INSERT INTO attandancemgmt_sangat_attendance VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows
    )
    centre = SimpleNamespace(
        id=source_to_target_id("legacy-django", "configmgmt_centre", 8),
        timezone="Australia/Melbourne",
    )
    session = _SangatSession(centre)
    context = MigrationContext("legacy-django", session, tmp_path, None)
    result = migrate_attendance(context, source, batch_size=1)
    assert result.status is RunStatus.BLOCKED
    assert len(session.added) == 1
    source.close()


def _v1_attendance(times: list[tuple[str | None, str | None, str | None]]) -> sqlite3.Connection:
    source = _attendance_source(row_count=0)
    source.execute("INSERT INTO sevamgmt_seva VALUES (999, 600, 8, NULL)")
    source.execute("INSERT INTO configmgmt_centre VALUES (8, 80)")
    source.execute("INSERT INTO configmgmt_address VALUES (80, 'VIC')")
    source.executemany(
        "INSERT INTO attandancemgmt_attendance VALUES "
        "(?, 'u', 'u', ?, ?, ?, '2026-04-01 00:00:00', '2026-04-01 00:00:00', 999)",
        [(index, *times_row) for index, times_row in enumerate(times, start=1)],
    )
    return source


def _import_v1(tmp_path: Path, source: sqlite3.Connection):
    centre = SimpleNamespace(id=source_to_target_id("legacy-django", "configmgmt_centre", 8))
    session = _AttendanceSession(centre)
    context = MigrationContext("legacy-django", session, tmp_path, None)
    result = migrate_attendance(context, source, batch_size=1)
    return result, context.issues, session.added


@pytest.mark.parametrize(
    ("v1_value", "instant", "business_day"),
    [
        pytest.param(
            "2026-04-05 02:30:00",
            datetime(2026, 4, 5, 2, 30, tzinfo=UTC),
            date(2026, 4, 5),
            id="clocks-go-back-day",
        ),
        pytest.param(
            "2026-10-04 02:30:00",
            datetime(2026, 10, 4, 2, 30, tzinfo=UTC),
            date(2026, 10, 4),
            id="clocks-go-forward-day",
        ),
        pytest.param(
            "2026-04-05 15:30:00",
            datetime(2026, 4, 5, 15, 30, tzinfo=UTC),
            date(2026, 4, 6),
            id="local-date-after-utc-date",
        ),
    ],
)
def test_naive_v1_attendance_time_is_utc(
    tmp_path: Path, v1_value: str, instant: datetime, business_day: date
) -> None:
    source = _v1_attendance([(v1_value, v1_value, v1_value)])
    result, issues, added = _import_v1(tmp_path, source)
    preflight = attendance_decision_issues(source)
    source.close()
    assert result.status is RunStatus.SUCCEEDED
    assert issues == []
    assert preflight == ()
    [row] = added
    assert (row.scheduled_time, row.start_time, row.end_time) == (instant, instant, instant)
    assert (row.event_time, row.event_end_time) == (instant, instant)
    assert row.business_day == business_day
    assert row.manual_reason is None


def test_v1_end_before_start_is_kept(tmp_path: Path) -> None:
    source = _v1_attendance([(None, "2026-04-06 05:00:00", "2026-04-06 04:00:00")])
    result, issues, added = _import_v1(tmp_path, source)
    source.close()
    assert result.status is RunStatus.SUCCEEDED
    assert issues == []
    [row] = added
    assert row.start_time == datetime(2026, 4, 6, 5, 0, tzinfo=UTC)
    assert row.end_time == datetime(2026, 4, 6, 4, 0, tzinfo=UTC)
    assert row.event_end_time == row.end_time
    assert row.manual_reason is None


def test_two_open_v1_sessions_on_one_day_stay_open(tmp_path: Path) -> None:
    source = _v1_attendance(
        [(None, "2026-04-07 01:00:00", None), (None, "2026-04-07 03:00:00", None)]
    )
    result, issues, added = _import_v1(tmp_path, source)
    source.close()
    assert result.status is RunStatus.SUCCEEDED
    assert issues == []
    assert [row.business_day for row in added] == [date(2026, 4, 7)] * 2
    assert [(row.end_time, row.event_end_time) for row in added] == [(None, None)] * 2
    assert [row.manual_reason for row in added] == [None, None]


def test_v1_rows_reconcile_as_they_are(tmp_path: Path) -> None:
    source = _v1_attendance(
        [
            ("2026-04-05 02:00:00", "2026-04-05 02:30:00", "2026-04-05 03:15:00"),
            (None, "2026-04-06 05:00:00", "2026-04-06 04:00:00"),
            (None, "2026-04-07 01:00:00", None),
            (None, "2026-04-07 03:00:00", None),
        ]
    )
    result, _, added = _import_v1(tmp_path, source)
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(
        engine,
        tables=[Centre.__table__, SevadarAttendance.__table__, SangatAttendance.__table__],
    )
    centre_id = str(source_to_target_id("legacy-django", "configmgmt_centre", 8))
    with Session(engine) as session:
        session.add(Centre(id=centre_id, name="Test centre", code="TC"))
        session.add_all(added)
        session.commit()
        stored_reasons = session.exec(select(SevadarAttendance.manual_reason)).all()
        reconciliation = reconcile_attendance(source, session, batch_size=1)
    engine.dispose()
    source.close()
    assert result.status is RunStatus.SUCCEEDED
    assert stored_reasons == [None] * 4
    assert reconciliation["ok"] is True
    assert reconciliation["sevadar_source_rows"] == 4


_UPLOAD_RUN = ("uploader", "2026-04-01 10:00:00", "2026-04-01 10:10:00.250000")


def _v1_recorded_rows(rows: list[tuple[str, str, str]]) -> sqlite3.Connection:
    """v1 rows as (created_by, start_time, created_dttm), with one upload run."""
    source = _attendance_source(row_count=0)
    source.execute("INSERT INTO sevamgmt_seva VALUES (999, 600, 8, NULL)")
    source.execute("INSERT INTO configmgmt_centre VALUES (8, 80)")
    source.execute("INSERT INTO configmgmt_address VALUES (80, 'VIC')")
    source.execute(
        "INSERT INTO configmgmt_dataimport VALUES (1, ?, ?, ?, ?)",
        (_UPLOAD_RUN[0], _UPLOAD_RUN[1], _UPLOAD_RUN[0], _UPLOAD_RUN[2]),
    )
    source.executemany(
        "INSERT INTO attandancemgmt_attendance VALUES (?, ?, ?, NULL, ?, NULL, ?, ?, 999)",
        [
            (index, creator, creator, start, created, created)
            for index, (creator, start, created) in enumerate(rows, start=1)
        ],
    )
    return source


_RECORDED_ROWS = [
    ("operator", "2026-04-05 02:30:00.123456", "2026-04-05 02:30:00.123456"),
    ("uploader", "2026-04-05 03:00:00", "2026-04-01 10:05:00"),
    ("uploader", "2026-04-05 03:00:00", "2026-04-01 10:00:00"),
    ("uploader", "2026-04-05 03:00:00", "2026-04-01 10:10:00.250000"),
    ("initial_migration", "2019-01-05 03:00:00", "2020-07-08 01:00:00"),
    ("operator", "2026-04-05 04:00:00", "2026-04-05 04:01:00"),
    ("operator", "2026-04-05 04:00:00", "2026-04-01 10:05:00"),
    ("uploader", "2026-04-05 04:00:00", "2026-04-01 10:10:01"),
]
_RECORDED_METHODS = [
    AttendanceCaptureMethod.CARD_SCAN,
    AttendanceCaptureMethod.IMPORT,
    AttendanceCaptureMethod.IMPORT,
    AttendanceCaptureMethod.IMPORT,
    AttendanceCaptureMethod.LEGACY_INITIAL,
    AttendanceCaptureMethod.MANUAL_ENTRY,
    AttendanceCaptureMethod.MANUAL_ENTRY,
    AttendanceCaptureMethod.MANUAL_ENTRY,
]


def test_v1_rows_keep_how_v1_recorded_them(tmp_path: Path) -> None:
    source = _v1_recorded_rows(_RECORDED_ROWS)
    result, issues, added = _import_v1(tmp_path, source)
    source.close()
    assert result.status is RunStatus.SUCCEEDED
    assert issues == []
    assert [row.capture_method for row in added] == _RECORDED_METHODS
    assert {row.source.value for row in added} == {"LEGACY"}


_RUN_WINDOW = (datetime(2026, 4, 1, 10, 0, tzinfo=UTC), datetime(2026, 4, 1, 10, 10, tzinfo=UTC))


@pytest.mark.parametrize(
    ("creator", "start_time", "expected"),
    [
        pytest.param(
            "uploader",
            "2026-04-01 10:05:00.123456",
            AttendanceCaptureMethod.CARD_SCAN,
            id="scan-inside-upload-run",
        ),
        pytest.param(
            "initial_migration",
            "2026-04-01 10:05:00",
            AttendanceCaptureMethod.IMPORT,
            id="initial-migration-inside-its-upload-run",
        ),
        pytest.param("uploader", None, AttendanceCaptureMethod.IMPORT, id="no-start-in-run"),
        pytest.param("operator", None, AttendanceCaptureMethod.MANUAL_ENTRY, id="no-start-typed"),
    ],
)
def test_v1_capture_rule_takes_the_first_match(
    creator: str, start_time: str | None, expected: AttendanceCaptureMethod
) -> None:
    values = {
        "created_by": creator,
        "start_time": start_time,
        "created_dttm": "2026-04-01 10:05:00",
    }
    runs = {"uploader": (_RUN_WINDOW,), "initial_migration": (_RUN_WINDOW,)}
    assert _legacy_capture_method(values, runs) is expected


def test_v1_capture_methods_pass_the_final_check(tmp_path: Path) -> None:
    source = _v1_recorded_rows(_RECORDED_ROWS)
    result, _, added = _import_v1(tmp_path, source)
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(
        engine,
        tables=[Centre.__table__, SevadarAttendance.__table__, SangatAttendance.__table__],
    )
    centre_id = str(source_to_target_id("legacy-django", "configmgmt_centre", 8))
    with Session(engine) as session:
        session.add(Centre(id=centre_id, name="Test centre", code="TC"))
        session.add_all(added)
        session.commit()
        reconciliation = reconcile_attendance(source, session, batch_size=1)
        changed = session.get(SevadarAttendance, added[1].id)
        assert changed is not None
        changed.capture_method = AttendanceCaptureMethod.MANUAL_ENTRY
        session.add(changed)
        session.commit()
        after_change = reconcile_attendance(source, session, batch_size=1)
    engine.dispose()
    source.close()
    assert result.status is RunStatus.SUCCEEDED
    assert reconciliation["ok"] is True
    assert reconciliation["sevadar_source_rows"] == len(_RECORDED_ROWS)
    assert after_change["ok"] is False


def test_earlier_attendance_fold_decision_is_accepted_and_ignored(tmp_path: Path) -> None:
    fixture = build_legacy_database(tmp_path / "source")
    media = build_media_manifest(fixture.media_root)
    manifest = build_source_manifest(
        fixture.database_path,
        config=SourceConfig(),
        media_manifest_digest=media_manifest_digest(media),
    )
    source = sqlite3.connect(fixture.database_path)
    source.row_factory = sqlite3.Row
    row = dict(source.execute("SELECT * FROM attandancemgmt_attendance WHERE id = 1300").fetchone())
    source.close()
    row_hash = SourceRef.from_row("attandancemgmt_attendance", 1300, row).source_row_hash
    # Same issue ID the importer gave a start-time fold question before v1 times were UTC.
    fold_issue = MigrationIssue(
        "ATTENDANCE_AMBIGUOUS_START_TIME",
        SourceRef.from_row(
            "attandancemgmt_attendance",
            "1300:start_time",
            {"row": row_hash, "field": "start_time"},
        ),
    )
    decision = {
        "issue_id": fold_issue.issue_id,
        "resolution": "MIGRATE",
        "source_identity_digest": source_identity_for(
            manifest.schema_signature,
            manifest.ordered_row_digests,
            media_manifest_digest(media),
        ).digest,
        "timestamp_field": "start_time",
        "fold": 0,
    }

    result = run_migration(
        fixture.database_path,
        fixture.media_root,
        tmp_path / "target.sqlite",
        database_centre_code="EC",
        decisions=(decision,),
        publish=False,
    )

    assert result.status is RunStatus.BLOCKED, [stage.error for stage in result.stages]
    resolved = result.target_db.parent.parent / "resolved-decisions.json"
    assert json.loads(resolved.read_text()) == []
    assert "attendance" in {stage.stage for stage in result.stages}


def test_check_ins_on_the_attendance_register_keep_no_area(tmp_path: Path) -> None:
    source = _v1_attendance(
        [(None, "2026-04-06 01:00:00", None), (None, "2026-04-07 01:00:00", None)]
    )
    source.execute("INSERT INTO sevamgmt_seva_area_detail VALUES (50, 'ATTE')")
    source.execute("UPDATE sevamgmt_seva SET assigned_team_id = 50 WHERE id = 999")
    result, issues, added = _import_v1(tmp_path, source)
    source.close()
    assert result.status is RunStatus.SUCCEEDED
    assert issues == []
    assert [row.seva_area_id for row in added] == [None, None]
    assert {row.logical_event_key for row in added} == {"legacy-django:sevamgmt_seva:999"}


def test_malformed_v1_import_run_time_names_the_import_table(tmp_path: Path) -> None:
    source = _v1_recorded_rows(_RECORDED_ROWS[:1])
    source.execute("UPDATE configmgmt_dataimport SET updated_dttm = 'not a time'")
    result, _, added = _import_v1(tmp_path, source)
    source.close()
    assert result.status is RunStatus.FAILED
    assert "configmgmt_dataimport row 1" in (result.error or "")
    assert added == []
