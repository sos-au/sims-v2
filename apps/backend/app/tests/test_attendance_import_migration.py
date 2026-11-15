"""Revision 0148: attendance import schema, person key backfill and permissions."""

from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import bindparam, event, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlmodel import create_engine

from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.models.base import new_uuid
from app.models.role_enum import READ_PERMISSIONS, ROLE_PERMISSIONS, Role, permission_id

pytestmark = [pytest.mark.unit, pytest.mark.migration]

BEFORE = "0147_check_in_active_seva_rule"
AFTER = "0148_attendance_import_fixes"
CODES = [
    "attendance_import.read",
    "attendance_import.upload",
    "attendance_import.match",
    "attendance_import.delete",
    "attendance_import.bulk",
]
NEW_INTAKE_COLUMNS = {
    "source_issuer",
    "person_key",
    "likely_contractor",
    "likely_contractor_source",
    "corrected_first_name",
    "corrected_last_name",
    "corrected_mobile",
    "corrected_email",
    "corrected_normalised_name",
    "corrected_normalised_mobile",
    "corrected_normalised_email",
}
STAMP = "CURRENT_TIMESTAMP"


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


def _engine(db_url: str):
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    return engine


def _insert_world(connection) -> None:
    connection.execute(
        text(
            "INSERT INTO centre (id, name, code, state, centre_type, timezone, is_active, "
            f"topology_version, created_at, updated_at) VALUES ('centre-x', 'Test Centre', "
            f"'TCX', 'VIC', 'PARENT', 'Australia/Melbourne', 1, 1, {STAMP}, {STAMP})"
        )
    )
    connection.execute(
        text(
            "INSERT INTO user (id, username, created_at, updated_at) "
            f"VALUES ('user-x', 'migrator', {STAMP}, {STAMP})"
        )
    )
    connection.execute(
        text(
            "INSERT INTO attendance_import_batch (id, created_at, updated_at, source_system, "
            "source_issuer, source_file_hash, source_revision, centre_id, intent, status, "
            "row_count, valid_count, invalid_count, submitted_at, actor_user_id, manifest_json, "
            f"row_version) VALUES ('batch-x', {STAMP}, {STAMP}, 'csv', 'issuer-x', 'h', 'r1', "
            f"'centre-x', 'ATTENDANCE', 'READY', 1, 1, 0, {STAMP}, 'user-x', '{{}}', 1)"
        )
    )


def _insert_record(connection, record_id: str, event_key: str, state: str = "UNMATCHED") -> None:
    connection.execute(
        text(
            "INSERT INTO attendance_intake_record (id, created_at, updated_at, batch_id, "
            "centre_id, source_row_reference, source_revision, raw_first_name, raw_last_name, "
            "raw_mobile, raw_payload_json, content_hash, validation_warnings_json, "
            "logical_event_key, state, row_version) VALUES (:id, CURRENT_TIMESTAMP, "
            "CURRENT_TIMESTAMP, 'batch-x', 'centre-x', :id, 'r1', 'Asha', 'Singh', "
            "'0400 111 222', '{}', 'hash', '[]', :event_key, :state, 1)"
        ),
        {"id": record_id, "event_key": event_key, "state": state},
    )


def _insert_live_record(
    connection, record_id: str, event_key: str, state: str = "UNMATCHED"
) -> None:
    _insert_record(connection, record_id, event_key, state)
    connection.execute(
        text("UPDATE attendance_intake_record SET source_issuer = 'issuer-x' WHERE id = :id"),
        {"id": record_id},
    )


def _insert_link(connection, link_id: str, record_id: str, event_key: str, state: str) -> None:
    connection.execute(
        text(
            "INSERT INTO attendance_reconciliation_decision (id, created_at, updated_at, "
            "intake_record_id, decision, expected_row_version, row_version_after, decision_key, "
            "evidence_snapshot_json, actor_user_id, payload_hash) SELECT :dec, CURRENT_TIMESTAMP, "
            "CURRENT_TIMESTAMP, :rec, 'MATCHED', 1, 2, :dec, '{}', 'user-x', 'p' "
            "WHERE NOT EXISTS (SELECT 1 FROM attendance_reconciliation_decision WHERE id = :dec)"
        ),
        {"dec": f"dec-{link_id}", "rec": record_id},
    )
    connection.execute(
        text(
            "INSERT INTO attendance_subject_link (id, created_at, updated_at, intake_record_id, "
            "attendance_id, subject_kind, subject_id, source_decision_id, state, revision, "
            "centre_id, source_issuer, logical_event_key) VALUES (:id, CURRENT_TIMESTAMP, "
            "CURRENT_TIMESTAMP, :rec, :att, 'PERMANENT', 'subject-x', :dec, :state, 1, "
            "'centre-x', 'issuer-x', :event_key)"
        ),
        {
            "id": link_id,
            "rec": record_id,
            "att": f"att-{link_id}",
            "dec": f"dec-{link_id}",
            "state": state,
            "event_key": event_key,
        },
    )


@pytest.fixture
def upgraded(tmp_path: Path):
    db_url = f"sqlite:///{tmp_path / 'import.db'}"
    _alembic(db_url, "upgrade", AFTER)
    engine = _engine(db_url)
    with engine.begin() as connection:
        _insert_world(connection)
    yield db_url, engine
    engine.dispose()


def test_0148_adds_columns_and_action_table(upgraded) -> None:
    _db_url, engine = upgraded
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    assert "attendance_import_action" in tables
    assert not {"attendance_bulk_operation", "attendance_bulk_chunk"} & tables
    intake = {column["name"] for column in inspector.get_columns("attendance_intake_record")}
    assert NEW_INTAKE_COLUMNS <= intake
    assert "value_set" in {c["name"] for c in inspector.get_columns("attendance_match_candidate")}
    assert "created_attendance" in {
        c["name"] for c in inspector.get_columns("attendance_subject_link")
    }
    assert "action_id" in {
        c["name"] for c in inspector.get_columns("attendance_reconciliation_decision")
    }
    action = {column["name"] for column in inspector.get_columns("attendance_import_action")}
    assert {
        "centre_id",
        "actor_user_id",
        "kind",
        "reason",
        "target_id",
        "summary_json",
        "undone_at",
        "undone_by",
        "undo_of_action_id",
    } <= action


def test_0148_link_uniqueness_applies_to_active_links_only(upgraded) -> None:
    _db_url, engine = upgraded
    with engine.begin() as connection:
        _insert_live_record(connection, "rec-1", "event-1")
        _insert_live_record(connection, "rec-2", "event-2")
        _insert_link(connection, "link-1", "rec-1", "event-1", "REVERSED")
        _insert_link(connection, "link-2", "rec-1", "event-1", "ACTIVE")
    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            _insert_link(connection, "link-3", "rec-1", "event-9", "ACTIVE")
    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            _insert_link(connection, "link-4", "rec-2", "event-1", "ACTIVE")
    with engine.begin() as connection:
        _insert_link(connection, "link-5", "rec-2", "event-1", "REVERSED")


def test_0148_queue_rejects_duplicate_active_event(upgraded) -> None:
    _db_url, engine = upgraded
    with engine.begin() as connection:
        _insert_live_record(connection, "rec-1", "event-1")
        _insert_live_record(connection, "rec-2", "event-1", state="SUPERSEDED")
        _insert_live_record(connection, "rec-3", "event-1", state="WITHDRAWN")
    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            _insert_live_record(connection, "rec-4", "event-1")


def test_0148_grants_import_permissions_to_national_admin_only(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'grants.db'}"
    _alembic(db_url, "upgrade", BEFORE)
    engine = _engine(db_url)
    custom_role = new_uuid()
    with engine.begin() as connection:
        _insert_world(connection)
        connection.execute(
            text(
                "INSERT INTO role (id, name, description, is_default, is_national, is_system, "
                "is_active, version, label, label_key, owner_centre_id, created_at, updated_at) "
                f"VALUES (:id, 'custom-import', 'x', 0, 0, 0, 1, 1, 'custom', 'custom', "
                f"'centre-x', {STAMP}, {STAMP})"
            ),
            {"id": custom_role},
        )
        connection.execute(
            text("INSERT INTO role_permission (role_id, permission_id) VALUES (:r, :p)"),
            {"r": custom_role, "p": permission_id("attendance.import")},
        )
    _alembic(db_url, "upgrade", AFTER)
    admin_id = str(uuid.uuid5(uuid.NAMESPACE_URL, "sims:role:NATIONAL_ADMIN"))
    with engine.connect() as connection:
        codes = {r[0] for r in connection.execute(text("SELECT code FROM permission"))}
        assert set(CODES) <= codes
        holders = connection.execute(
            text(
                "SELECT DISTINCT role_id FROM role_permission WHERE permission_id IN :ids"
            ).bindparams(bindparam("ids", expanding=True)),
            {"ids": [permission_id(code) for code in CODES]},
        ).all()
        assert {row[0] for row in holders} == {admin_id}
        admin_count = connection.execute(
            text(
                "SELECT COUNT(*) FROM role_permission WHERE role_id = :r AND permission_id "
                "IN (SELECT id FROM permission WHERE code LIKE 'attendance_import.%')"
            ),
            {"r": admin_id},
        ).scalar_one()
        assert admin_count == len(CODES)
    engine.dispose()


def test_0148_backfills_issuer_and_person_key(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'backfill.db'}"
    _alembic(db_url, "upgrade", BEFORE)
    engine = _engine(db_url)
    with engine.begin() as connection:
        _insert_world(connection)
        _insert_record(connection, "rec-1", "event-1")
        _insert_record(connection, "rec-2", "event-2")
        connection.execute(
            text("UPDATE attendance_intake_record SET raw_mobile = '4.12E+08' WHERE id = 'rec-2'")
        )
        _insert_record(connection, "rec-3", "event-3")
        connection.execute(
            text("UPDATE attendance_intake_record SET raw_mobile = NULL WHERE id = 'rec-3'")
        )
        _insert_record(connection, "rec-4", "event-4")
        connection.execute(
            text("UPDATE attendance_intake_record SET raw_mobile = NULL WHERE id = 'rec-4'")
        )
    _alembic(db_url, "upgrade", AFTER)
    with engine.connect() as connection:
        rows = {
            row.id: row
            for row in connection.execute(
                text("SELECT id, source_issuer, person_key FROM attendance_intake_record")
            )
        }
    assert {row.source_issuer for row in rows.values()} == {"issuer-x"}
    assert all(row.person_key and len(row.person_key) == 64 for row in rows.values())
    # A blank or unreadable mobile with no email keeps each row its own person.
    assert len({rows[r].person_key for r in ("rec-2", "rec-3", "rec-4")}) == 3
    assert rows["rec-1"].person_key not in {rows[r].person_key for r in ("rec-2", "rec-3")}
    engine.dispose()


def test_0148_downgrade_restores_previous_schema(upgraded) -> None:
    db_url, engine = upgraded
    _alembic(db_url, "downgrade", BEFORE)
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    assert "attendance_import_action" not in tables
    assert {"attendance_bulk_operation", "attendance_bulk_chunk"} <= tables
    intake = {column["name"] for column in inspector.get_columns("attendance_intake_record")}
    assert not NEW_INTAKE_COLUMNS & intake
    link_indexes = {index["name"] for index in inspector.get_indexes("attendance_subject_link")}
    assert "uq_attendance_subject_link_event" in link_indexes
    with engine.connect() as connection:
        codes = {r[0] for r in connection.execute(text("SELECT code FROM permission"))}
    assert not set(CODES) & codes
    _alembic(db_url, "upgrade", AFTER)


def test_import_read_is_restricted_and_not_an_admin_grant() -> None:
    assert "attendance_import.read" not in READ_PERMISSIONS
    assert not any(p.startswith("attendance_import.") for p in ROLE_PERMISSIONS[Role.CENTRE_ADMIN])
    assert set(CODES) <= ROLE_PERMISSIONS[Role.NATIONAL_ADMIN]
    assert not any(
        p.startswith("attendance_import.") for p in ROLE_PERMISSIONS[Role.NATIONAL_VIEWER]
    )


def test_0148_downgrade_restores_triggers_on_recreated_bulk_tables(upgraded) -> None:
    db_url, engine = upgraded
    _alembic(db_url, "downgrade", BEFORE)
    with engine.connect() as connection:
        triggers = {
            r[0]
            for r in connection.execute(text("SELECT name FROM sqlite_master WHERE type='trigger'"))
        }
    assert "trg_attendance_bulk_chunk_updated_at" in triggers
    assert "trg_attendance_subject_link_updated_at" in triggers
    _alembic(db_url, "upgrade", AFTER)


def test_0148_refuses_duplicate_live_events(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'dupes.db'}"
    _alembic(db_url, "upgrade", BEFORE)
    engine = _engine(db_url)
    with engine.begin() as connection:
        _insert_world(connection)
        _insert_record(connection, "rec-1", "event-1")
        _insert_record(connection, "rec-2", "event-1")
        _insert_record(connection, "rec-3", "event-1", state="SUPERSEDED")
    with pytest.raises(RuntimeError, match=r"1 group\(s\) of import rows"):
        _alembic(db_url, "upgrade", AFTER)
    engine.dispose()


def _backfill_key(tmp_path: Path, *, mobile: str | None, email: str | None) -> str:
    db_url = f"sqlite:///{tmp_path / 'key.db'}"
    _alembic(db_url, "upgrade", BEFORE)
    engine = _engine(db_url)
    with engine.begin() as connection:
        _insert_world(connection)
        _insert_record(connection, "rec-d", "event-1")
        connection.execute(
            text(
                "UPDATE attendance_intake_record SET raw_first_name = ' Raj ', "
                "raw_last_name = 'KUMAR', raw_mobile = :mobile, raw_email = :email "
                "WHERE id = 'rec-d'"
            ),
            {"mobile": mobile, "email": email},
        )
    _alembic(db_url, "upgrade", AFTER)
    with engine.connect() as connection:
        key = connection.execute(
            text("SELECT person_key FROM attendance_intake_record WHERE id = 'rec-d'")
        ).scalar_one()
    engine.dispose()
    return key


def test_0148_person_key_matches_frozen_algorithm(tmp_path: Path) -> None:
    # Literal digests of "raj|kumar|412345678||||" and the variants below, computed
    # from the key definition, not by calling the migration function.
    typed = _backfill_key(tmp_path, mobile="+61 412 345 678", email=None)
    assert typed == "1f11745d90a9c3f3efacef6b5d10f14d912666465932daf9be6c1084bc305d9e"
    (tmp_path / "key.db").unlink()
    with_email = _backfill_key(tmp_path, mobile=None, email="Raj@Example.test")
    assert with_email == "f798cedd5e78db9e75f4aaf210b7675a32eecec7f535b5e7260f0585314cdaff"
    (tmp_path / "key.db").unlink()
    nothing = _backfill_key(tmp_path, mobile="", email=None)
    assert nothing == "dae081a6d61cbfd75a8bf219f0468268f54a949a261f9634e577fcba117c5b2a"
    (tmp_path / "key.db").unlink()
    excel = _backfill_key(tmp_path, mobile="4.12E+08", email="raj@example.test")
    assert excel == "f798cedd5e78db9e75f4aaf210b7675a32eecec7f535b5e7260f0585314cdaff"


def test_0148_person_key_with_corrected_values_matches_frozen_algorithm() -> None:
    # Corrected columns do not exist before 0148, so only the function can see them.
    from importlib import import_module

    module = import_module("app.alembic.versions.0148_attendance_import_fixes")
    key = module._person_key(
        "rec-d",
        first=" Raj ",
        last="KUMAR",
        mobile="+61 412 345 678",
        raw_email=None,
        corrected_first="Rajesh",
        corrected_last=None,
        corrected_mobile="0412 345 679",
        corrected_email=None,
    )
    assert key == "58449efb83f8927b8deb1f8e5c88c0bbffe0fb5d636e1043b52fb828059ed411"


def test_0148_downgrade_refuses_when_import_history_exists(upgraded) -> None:
    db_url, engine = upgraded
    with engine.begin() as connection:
        _insert_live_record(connection, "rec-1", "event-1")
        _insert_link(connection, "link-1", "rec-1", "event-1", "REVERSED")
    with pytest.raises(RuntimeError, match=r"1 reversed attendance link\(s\)"):
        _alembic(db_url, "downgrade", BEFORE)
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM attendance_subject_link"))
        connection.execute(text("UPDATE attendance_intake_record SET state = 'ALREADY_RECORDED'"))
    with pytest.raises(RuntimeError, match=r"1 import row\(s\) are already recorded"):
        _alembic(db_url, "downgrade", BEFORE)


def test_0148_batch_may_repeat_source_id_but_not_event(upgraded) -> None:
    _db_url, engine = upgraded
    with engine.begin() as connection:
        _insert_live_record(connection, "rec-1", "event-1")
        _insert_live_record(connection, "rec-2", "event-2")
        connection.execute(text("UPDATE attendance_intake_record SET source_row_reference = '123'"))
    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            _insert_live_record(connection, "rec-3", "event-1")
    indexes = {item["name"] for item in inspect(engine).get_indexes("attendance_intake_record")}
    assert "uq_attendance_intake_batch_event" in indexes
    constraints = {
        item["name"] for item in inspect(engine).get_unique_constraints("attendance_intake_record")
    }
    assert "uq_attendance_intake_batch_row" not in constraints


def test_0148_downgrade_refuses_when_source_id_repeats_in_a_batch(upgraded) -> None:
    db_url, engine = upgraded
    with engine.begin() as connection:
        _insert_live_record(connection, "rec-1", "event-1")
        _insert_live_record(connection, "rec-2", "event-2")
        connection.execute(text("UPDATE attendance_intake_record SET source_row_reference = '123'"))
    with pytest.raises(RuntimeError, match=r"1 upload\(s\) hold the same source ID"):
        _alembic(db_url, "downgrade", BEFORE)
    with engine.begin() as connection:
        connection.execute(text("UPDATE attendance_intake_record SET source_row_reference = id"))
    _alembic(db_url, "downgrade", BEFORE)
    constraints = {
        item["name"] for item in inspect(engine).get_unique_constraints("attendance_intake_record")
    }
    assert "uq_attendance_intake_batch_row" in constraints
