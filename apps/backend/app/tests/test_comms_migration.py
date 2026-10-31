"""Revision 0140: Comms Management tables, permission seed, and the schemas that
read and write them."""

from __future__ import annotations

import json
import os
import warnings
from collections.abc import Iterable
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from pydantic import ValidationError
from sqlalchemy import event, inspect, text
from sqlalchemy.exc import IntegrityError, SAWarning
from sqlmodel import Session, SQLModel, create_engine

from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.models.centre import Centre
from app.models.comms import (
    DEFAULT_DAY_RULES,
    CommsAudience,
    CommsAudienceCreate,
    CommsAudienceRead,
    CommsAudienceUpdate,
    CommsListEntry,
    CommsListEntryCreate,
    CommsListEntryRead,
    DayRule,
    DayRuleMode,
    DayRuleScope,
    ListKind,
    MembershipMode,
    TargetKind,
)
from app.models.role_enum import Role
from app.models.sangat import Sangat
from app.models.seva_area import EventType, SevaArea
from app.models.sevadar import Sevadar
from app.tests.conftest import _run_migrations

pytestmark = pytest.mark.unit

TABLES = {"comms_audience", "comms_list_entry"}
CODES = {"comms.read", "comms.write", "comms.export", "comms.reconciliation.export"}
UNTIL_0139 = "0139_phone_tree"
SYNTHETIC_PHONE = "+61412000001"


def _engine(db_url: str):
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    return engine


def _shape(db_url: str) -> tuple[set[str], set[str], set[tuple[str, str]]]:
    engine = _engine(db_url)
    try:
        with engine.connect() as connection:
            tables = set(inspect(connection).get_table_names()) & TABLES
            codes = set(
                connection.execute(
                    text("SELECT code FROM permission WHERE code LIKE 'comms.%'")
                ).scalars()
            )
            links = connection.execute(
                text(
                    "SELECT r.name, p.code FROM role_permission rp "
                    "JOIN role r ON r.id = rp.role_id "
                    "JOIN permission p ON p.id = rp.permission_id "
                    "WHERE p.code LIKE 'comms.%'"
                )
            ).all()
    finally:
        engine.dispose()
    return tables, codes, {(name, code) for name, code in links}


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


def _links(roles: Iterable[Role]) -> set[tuple[str, str]]:
    return {(role.value, code) for role in roles for code in CODES}


@pytest.mark.migration
def test_comms_migration_round_trip(tmp_path: Path):
    db_url = f"sqlite:///{tmp_path / 'comms.db'}"
    _run_migrations(db_url)

    expected_links = _links([Role.NATIONAL_ADMIN, Role.CENTRE_ADMIN, Role.COORDINATOR])
    assert _shape(db_url) == (TABLES, CODES, expected_links)

    _alembic(db_url, "downgrade", UNTIL_0139)
    assert _shape(db_url) == (set(), set(), set())

    _alembic(db_url, "upgrade", "head")
    assert _shape(db_url) == (TABLES, CODES, expected_links)


class _Fixture:
    def __init__(self, session: Session) -> None:
        self.session = session
        centre = Centre(name="Test Centre One", code="TC1", state="VIC")
        event_type = EventType(code="ET-COMMS", name="Comms type")
        session.add_all([centre, event_type])
        session.flush()
        self.category = SevaArea(
            parent_centre_id=centre.id,
            event_type_id=event_type.id,
            name="Test Category",
            code="CAT.COMMS",
            depth=0,
        )
        session.add(self.category)
        session.flush()
        self.team = SevaArea(
            parent_centre_id=centre.id,
            parent_id=self.category.id,
            event_type_id=event_type.id,
            name="Test Team",
            code="CAT.COMMS.TEAM",
            depth=1,
        )
        sangat = Sangat(centre_id=centre.id, first_name="Test", last_name="Sevadar One")
        session.add_all([self.team, sangat])
        session.flush()
        self.sevadar = Sevadar(sangat_id=sangat.id, simsv1_sevadar_id=900001)
        session.add(self.sevadar)
        session.flush()
        self.centre = centre
        self.audience = self.new_audience("Pool list")
        session.commit()

    def new_audience(self, name: str, **overrides: object) -> CommsAudience:
        values: dict[str, object] = {
            "centre_id": self.centre.id,
            "name": name,
            "purpose": "POOL_COMMUNITY",
            "category_area_id": self.category.id,
            "team_area_id": self.team.id,
            "membership_mode": MembershipMode.ONLY_SELECTED_IN_CATEGORY.value,
            **overrides,
        }
        audience = CommsAudience(**values)
        self.session.add(audience)
        return audience

    def entry(self, **overrides: object) -> CommsListEntry:
        values: dict[str, object] = {
            "audience_id": self.audience.id,
            "list_kind": ListKind.EXCLUDE.value,
            "target_kind": TargetKind.NUMBER.value,
            "phone_e164": SYNTHETIC_PHONE,
            "reason": "Test reason",
        }
        values.update(overrides)
        return CommsListEntry(**values)


def _rejects(session: Session, row: SQLModel) -> None:
    session.add(row)
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


@pytest.mark.migration
def test_audience_defaults_and_unique_name(migrated_session: Session):
    fx = _Fixture(migrated_session)
    stored = migrated_session.get(CommsAudience, fx.audience.id)
    assert stored is not None
    assert json.loads(stored.sevadar_statuses_json) == ["Active"]
    assert json.loads(stored.member_statuses_json) == ["ACTIVE"]
    assert json.loads(stored.ignored_area_ids_json) == []
    assert json.loads(stored.day_rules_json) == [
        rule.model_dump(mode="json") for rule in DEFAULT_DAY_RULES
    ]
    assert (stored.attendance_enabled, stored.attendance_threshold) == (True, 1)
    assert (stored.attendance_window_months, stored.group_size) == (18, 50)
    assert (stored.revision, stored.is_active) == (1, True)

    _rejects(migrated_session, fx.new_audience("Pool list"))


@pytest.mark.migration
def test_audience_rejects_unknown_membership_mode(migrated_session: Session):
    fx = _Fixture(migrated_session)
    _rejects(migrated_session, fx.new_audience("Other list", membership_mode="EVERYONE"))


@pytest.mark.migration
def test_list_entry_target_check(migrated_session: Session):
    fx = _Fixture(migrated_session)
    session = migrated_session

    _rejects(session, fx.entry(sevadar_id=fx.sevadar.id))
    _rejects(session, fx.entry(phone_e164=None))
    _rejects(
        session,
        fx.entry(target_kind=TargetKind.SEVADAR.value, phone_e164=None, sevadar_id=None),
    )
    _rejects(
        session,
        fx.entry(target_kind=TargetKind.SEVADAR.value, sevadar_id=fx.sevadar.id),
    )
    _rejects(session, fx.entry(list_kind="MAYBE"))

    key = f"{fx.audience.id}:EXCLUDE:{SYNTHETIC_PHONE}"
    session.add(fx.entry(active_key=key))
    session.commit()
    _rejects(session, fx.entry(active_key=key))

    # Removed entries carry no key, so any number of them can coexist.
    session.add_all([fx.entry(active_key=None), fx.entry(active_key=None)])
    session.add(
        fx.entry(
            list_kind=ListKind.INCLUDE.value,
            target_kind=TargetKind.SEVADAR.value,
            phone_e164=None,
            sevadar_id=fx.sevadar.id,
            active_key=f"{fx.audience.id}:INCLUDE:{fx.sevadar.id}",
        )
    )
    session.commit()


def _ignorable_index(diff: tuple) -> bool:
    # AuditBase indexes created_by on the model; no migration has ever created it.
    return (
        diff[0] == "add_index"
        and diff[1].columns.keys() == ["created_by"]
        and diff[1].table.name in TABLES
    )


def _diffs_for_tables(db_url: str) -> list[str]:
    engine = _engine(db_url)
    try:
        with engine.connect() as connection:
            context = MigrationContext.configure(
                connection,
                opts={
                    "compare_type": True,
                    "compare_server_default": True,
                    "include_name": lambda name, kind, parents: kind != "table" or name in TABLES,
                    "include_object": lambda obj, name, kind, reflected, compare_to: (
                        kind != "table" or name in TABLES
                    ),
                },
            )
            with warnings.catch_warnings():
                # The attendance reconciliation tables form an old FK cycle; it
                # has nothing to do with the comms tables compared here.
                warnings.filterwarnings(
                    "ignore", message="Cannot correctly sort tables", category=SAWarning
                )
                raw = compare_metadata(context, SQLModel.metadata)
    finally:
        engine.dispose()
    flat = [d for item in raw for d in (item if isinstance(item, list) else [item])]
    return [_describe(d) for d in flat if not _ignorable_index(d)]


def _describe(diff: tuple) -> str:
    kind = diff[0]
    if kind.startswith("modify_"):
        return f"{kind} {diff[2]}.{diff[3]}"
    target = diff[1]
    return f"{kind} {getattr(target, 'name', None) or target}"


@pytest.mark.migration
def test_models_match_migrated_schema(tmp_path: Path):
    db_url = f"sqlite:///{tmp_path / 'comms-drift.db'}"
    _run_migrations(db_url)
    assert _diffs_for_tables(db_url) == []


@pytest.mark.migration
def test_named_constraints_exist(migrated_session: Session):
    inspector = inspect(migrated_session.bind)
    assert {u["name"] for u in inspector.get_unique_constraints("comms_audience")} == {
        "uq_comms_audience_centre_name"
    }
    assert {u["name"] for u in inspector.get_unique_constraints("comms_list_entry")} == {
        "uq_comms_list_entry_active_key"
    }
    entry_checks = {c["name"] for c in inspector.get_check_constraints("comms_list_entry")}
    assert entry_checks == {"ck_comms_list_entry_list_kind", "ck_comms_list_entry_target"}
    audience_checks = {c["name"] for c in inspector.get_check_constraints("comms_audience")}
    assert audience_checks == {"ck_comms_audience_membership_mode"}


def test_default_day_rules_are_sunday_full_day_and_wednesday_evening():
    assert DEFAULT_DAY_RULES == [
        DayRule(weekday=6, mode=DayRuleMode.FULL_DAY, applies_to=DayRuleScope.ALL),
        DayRule(
            weekday=2,
            mode=DayRuleMode.FROM_TIME,
            from_time="18:00",
            applies_to=DayRuleScope.OTHER_SEVA_HOLDERS,
        ),
    ]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"mode": "FROM_TIME"},
        {"mode": "FULL_DAY", "from_time": "18:00"},
        {"mode": "FROM_TIME", "from_time": "24:00"},
        {"mode": "FROM_TIME", "from_time": "9:30"},
        {"mode": "FROM_TIME", "from_time": "18:60"},
        {"mode": "FULL_DAY", "weekday": 7},
        {"mode": "FULL_DAY", "weekday": -1},
    ],
)
def test_day_rule_rejects_bad_input(kwargs: dict[str, object]):
    values: dict[str, object] = {"weekday": 2, "applies_to": "ALL", **kwargs}
    with pytest.raises(ValidationError):
        DayRule(**values)


def test_day_rule_accepts_boundary_times():
    for value in ("00:00", "23:59"):
        rule = DayRule(weekday=0, mode="FROM_TIME", from_time=value, applies_to="ALL")
        assert rule.from_time == value


def _create(**overrides: object) -> CommsAudienceCreate:
    values: dict[str, object] = {
        "centre_id": "centre-1",
        "name": "  Pool list  ",
        "purpose": "POOL_COMMUNITY",
        "category_area_id": "category-1",
        "team_area_id": "team-1",
        **overrides,
    }
    return CommsAudienceCreate(**values)


def test_create_applies_documented_defaults():
    payload = _create()
    assert payload.name == "Pool list"
    assert payload.membership_mode is MembershipMode.ONLY_SELECTED_IN_CATEGORY
    assert [s.value for s in payload.sevadar_statuses] == ["Active"]
    assert [s.value for s in payload.member_statuses] == ["ACTIVE"]
    assert payload.attendance_enabled is True
    assert (payload.attendance_threshold, payload.attendance_window_months) == (1, 18)
    assert payload.group_size == 50
    assert payload.day_rules is None
    assert payload.ignored_area_ids is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"name": "   "},
        {"name": "x" * 121},
        {"purpose": "pool"},
        {"purpose": "AB"},
        {"purpose": "A" * 41},
        {"purpose": "1POOL"},
        {"attendance_threshold": 0},
        {"attendance_threshold": 367},
        {"attendance_window_months": 0},
        {"attendance_window_months": 61},
        {"group_size": 0},
        {"group_size": 1025},
        {"sevadar_statuses": []},
        {"sevadar_statuses": ["Retired"]},
        {"member_statuses": []},
        {"member_statuses": ["Active"]},
        {"membership_mode": "EVERYONE"},
        {
            "day_rules": [
                {"weekday": 2, "mode": "FULL_DAY", "applies_to": "ALL"},
                {"weekday": 2, "mode": "FROM_TIME", "from_time": "18:00", "applies_to": "ALL"},
            ]
        },
    ],
)
def test_create_rejects_out_of_bounds_values(overrides: dict[str, object]):
    with pytest.raises(ValidationError):
        _create(**overrides)


@pytest.mark.parametrize(
    "overrides",
    [
        {"attendance_threshold": 1, "attendance_window_months": 1, "group_size": 1},
        {"attendance_threshold": 366, "attendance_window_months": 60, "group_size": 1024},
    ],
)
def test_create_accepts_bound_edges(overrides: dict[str, object]):
    assert _create(**overrides).group_size == overrides["group_size"]


def test_update_adds_expected_revision_and_has_no_centre():
    assert "centre_id" not in CommsAudienceUpdate.model_fields
    assert CommsAudienceUpdate.model_fields["expected_revision"].is_required()
    payload = CommsAudienceUpdate(
        expected_revision=3,
        name="Pool list",
        purpose="POOL_COMMUNITY",
        category_area_id="category-1",
        team_area_id="team-1",
    )
    assert payload.expected_revision == 3


def test_audience_read_parses_json_columns(migrated_session: Session):
    fx = _Fixture(migrated_session)
    read = CommsAudienceRead.from_audience(fx.audience)
    assert read.id == fx.audience.id
    assert read.membership_mode is MembershipMode.ONLY_SELECTED_IN_CATEGORY
    assert [s.value for s in read.sevadar_statuses] == ["Active"]
    assert [s.value for s in read.member_statuses] == ["ACTIVE"]
    assert read.day_rules == DEFAULT_DAY_RULES
    assert read.ignored_area_ids == []
    assert (read.revision, read.is_active) == (1, True)
    assert read.created_at is not None


def _entry_create(**overrides: object) -> CommsListEntryCreate:
    values: dict[str, object] = {
        "list_kind": "EXCLUDE",
        "target_kind": "NUMBER",
        "phone": "0412 000 001",
        "reason": "  Asked to be removed  ",
        **overrides,
    }
    return CommsListEntryCreate(**values)


def test_entry_create_strips_reason_and_matches_target():
    payload = _entry_create()
    assert payload.reason == "Asked to be removed"
    sevadar = _entry_create(target_kind="SEVADAR", phone=None, sevadar_id="sevadar-1")
    assert sevadar.sevadar_id == "sevadar-1"


@pytest.mark.parametrize(
    "overrides",
    [
        {"phone": None},
        {"phone": "0412 000 001", "sevadar_id": "sevadar-1"},
        {"target_kind": "SEVADAR", "phone": None, "sevadar_id": None},
        {"target_kind": "SEVADAR", "phone": "0412 000 001", "sevadar_id": "sevadar-1"},
        {"reason": "   "},
        {"reason": "x" * 501},
        {"list_kind": "MAYBE"},
    ],
)
def test_entry_create_rejects_mismatched_or_bad_input(overrides: dict[str, object]):
    with pytest.raises(ValidationError):
        _entry_create(**overrides)


def test_entry_read_builds_from_row(migrated_session: Session):
    fx = _Fixture(migrated_session)
    row = fx.entry(created_by="user-1")
    migrated_session.add(row)
    migrated_session.commit()
    read = CommsListEntryRead.model_validate(row)
    assert (read.list_kind, read.target_kind) == (ListKind.EXCLUDE, TargetKind.NUMBER)
    assert (read.phone_e164, read.sevadar_id) == (SYNTHETIC_PHONE, None)
    assert (read.reason, read.created_by) == ("Test reason", "user-1")
    assert read.audience_id == fx.audience.id
