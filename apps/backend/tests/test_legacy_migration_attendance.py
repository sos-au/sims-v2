"""Focused tests for timezone-safe legacy attendance migration."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from sqlmodel import Session, SQLModel, create_engine

from app.legacy_migration.context import MigrationContext, source_to_target_id
from app.legacy_migration.stages.attendance import (
    _ATTENDANCE_COLUMNS,
    AmbiguousWallTime,
    NonexistentWallTime,
    UnresolvedAttendanceAmbiguity,
    _ambiguity_issue,
    _attendance_projection,
    _attendance_target_values,
    _effective_seva_scope,
    _load_target_centres,
    _reconcile_projection,
    _sangat_count,
    _sangat_projection,
    _source_timezone,
    _timestamp,
    attendance_decision_issues,
    local_timestamp_to_utc,
    migrate_attendance,
    reconcile_attendance,
)
from app.legacy_migration.stages.reference import _centre_state_timezone
from app.legacy_migration.types import RunStatus, SourceRef, issue_id_for
from app.models.attendance import SevadarAttendance
from app.models.centre import Centre
from app.models.sevadar import Sevadar

pytestmark = [pytest.mark.unit, pytest.mark.migration]


def test_normal_local_time_converts_to_utc() -> None:
    value = local_timestamp_to_utc("2024-04-07T04:30:00", ZoneInfo("Australia/Melbourne"))
    assert value == datetime(2024, 4, 6, 18, 30, tzinfo=UTC)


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


def test_nonexistent_local_time_is_rejected() -> None:
    with pytest.raises(NonexistentWallTime):
        local_timestamp_to_utc("2019-10-06T02:30:00", ZoneInfo("Australia/Melbourne"))


def test_ambiguous_local_time_requires_explicit_fold() -> None:
    value = "2019-04-07T02:18:00"
    with pytest.raises(AmbiguousWallTime):
        local_timestamp_to_utc(value, ZoneInfo("Australia/Melbourne"))
    assert local_timestamp_to_utc(value, ZoneInfo("Australia/Melbourne"), fold=0) == datetime(
        2019, 4, 6, 15, 18, tzinfo=UTC
    )
    assert local_timestamp_to_utc(value, ZoneInfo("Australia/Melbourne"), fold=1) == datetime(
        2019, 4, 6, 16, 18, tzinfo=UTC
    )


def test_melbourne_required_decision_is_not_guessed() -> None:
    with pytest.raises(AmbiguousWallTime, match="2019-04-07T02:18:00"):
        local_timestamp_to_utc("2019-04-07T02:18:00", ZoneInfo("Australia/Melbourne"))


def test_unresolved_fold_exposes_stable_issue(tmp_path) -> None:
    context = MigrationContext("legacy-django", _FakeSession(), tmp_path, None)
    ref = SourceRef.from_row(
        "attandancemgmt_attendance", 1, {"id": 1, "start_time": "2019-04-07T02:18:00"}
    )
    with pytest.raises(UnresolvedAttendanceAmbiguity) as error:
        _timestamp(
            context, ref, "start_time", "2019-04-07T02:18:00", ZoneInfo("Australia/Melbourne")
        )
    assert error.value.issue.kind == "ATTENDANCE_AMBIGUOUS_START_TIME"
    assert (
        error.value.issue.issue_id
        == _ambiguity_issue(
            ref,
            "start_time",
            datetime(2019, 4, 7, 2, 18),
            ZoneInfo("Australia/Melbourne"),
        ).issue_id
    )


def test_explicit_offset_is_preserved() -> None:
    value = local_timestamp_to_utc("2024-01-01T12:00:00+11:00", ZoneInfo("Australia/Melbourne"))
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


def test_reconciliation_projection_applies_approved_fold() -> None:
    values = {
        "id": 1,
        "scheduled_time": None,
        "start_time": "2019-04-07T02:18:00",
        "end_time": None,
        "seva_id": 77,
        "created_dttm": "2024-01-01T00:00:00",
        "updated_dttm": "2024-01-01T00:00:00",
        "created_by": "u",
        "updated_by": "u",
    }
    source_ref = SourceRef.from_row("attandancemgmt_attendance", 1, values)
    issue = _ambiguity_issue(
        source_ref, "start_time", datetime(2019, 4, 7, 2, 18), ZoneInfo("Australia/Melbourne")
    )
    projection = _attendance_projection(
        values,
        {"id": 77, "sevadar_id": 600, "centre_id": 8},
        SimpleNamespace(timezone="Australia/Melbourne"),
        None,
        "legacy-django",
        (
            {
                "issue_id": issue.issue_id,
                "resolution": "MIGRATE",
                "timestamp_field": "start_time",
                "fold": 1,
            },
        ),
    )
    assert projection["start_time"] == datetime(2019, 4, 6, 16, 18, tzinfo=UTC)
    assert projection["centre_id"] == str(
        source_to_target_id("legacy-django", "configmgmt_centre", 8)
    )
    assert projection["sevadar_id"] == str(
        source_to_target_id("legacy-django", "sevamgmt_sevadar", 600)
    )


def test_reversed_attendance_window_is_normalised() -> None:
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
    )
    assert projection["end_time"] == projection["start_time"]
    assert projection["manual_reason"] == "attendance end time normalised to start time"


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
        CREATE TABLE configmgmt_centre (
            centre_id INTEGER PRIMARY KEY, centre_address_id INTEGER
        );
        CREATE TABLE configmgmt_address (
            address_id INTEGER PRIMARY KEY, state_id TEXT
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


def test_reconciliation_skips_quarantined_dst_gap(tmp_path) -> None:
    source = _attendance_source()
    source.execute("INSERT INTO sevamgmt_seva VALUES (999, 600, 8, NULL)")
    source.execute("UPDATE attandancemgmt_attendance SET start_time = '2019-10-06T02:30:00'")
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
