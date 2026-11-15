"""Cross-cutting database integrity coverage for Plan 12."""

from __future__ import annotations

import hashlib
import importlib
import json
import os
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import event, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, create_engine

from app.api.routes.sangat import SangatCreate2
from app.api.routes.sevadars import SevadarRegister, SevadarUpdate
from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.models import sevadar as sevadar_models
from app.models.base import new_uuid
from app.models.centre import Centre
from app.models.sangat import GenderEnum, Sangat, SangatStatus, TitleEnum
from app.models.seva import SevaRole, SevaStatus
from app.models.seva_area import Event, EventType, SevaArea
from app.models.seva_demand import SevaDemand
from app.models.sevadar import Sevadar, SevdarRead
from app.tests.conftest import _run_migrations, insert_historical_centre


def test_live_sevadar_schema_uses_simsv1_ids_and_drops_year_initiated() -> None:
    assert "legacy_sevadar_id" not in Sevadar.model_fields
    assert "year_initiated" not in Sevadar.model_fields
    assert "simsv1_sevadar_id" in Sevadar.model_fields
    assert "simsv1_card_id" not in Sevadar.model_fields
    assert "year_initiated" not in SevadarRegister.model_fields
    assert "year_initiated" not in SevadarUpdate.model_fields
    assert "year_initiated" not in SevdarRead.model_fields


pytestmark = [pytest.mark.integration, pytest.mark.regression]


def test_live_domain_values_match_approved_contract() -> None:
    status_enum = getattr(sevadar_models, "SevadarStatus", None)
    assert status_enum is not None
    assert {value.value for value in status_enum} == {
        "Active",
        "Cancelled",
        "On Break",
        "Pipeline",
        "Closed",
        "Blocked",
    }
    assert {value.value for value in GenderEnum} == {"MALE", "FEMALE"}
    assert {value.value for value in TitleEnum} == {"MR", "MRS", "MS", "OTHER"}
    assert {value.value for value in SevaRole} == {
        "SEVADAR",
        "HEAD_SEVADAR",
        "SECOND_INCHARGE",
        "RELIEF_SEVADAR",
        "ASSISTANT_SECRETARY",
        "TREASURER",
        "CONVENOR",
        "SECRETARY",
        "NATIONAL_TREASURER",
        "CHAIRMAN",
        "REPRESENTATIVE",
        "THIRD_INCHARGE",
        "SECONDARY",
        "SECONDARY_BEFORE",
        "SECONDARY_AFTER",
    }
    assert {value.value for value in SangatStatus} == {
        "ACTIVE",
        "INACTIVE",
        "LEFT_COUNTRY",
        "OPTOUT",
        "MOVED_INTERSTATE",
        "UNREACHABLE_BY_PHONE",
    }
    assert {value.value for value in SevaStatus} == {"ACTIVE", "INACTIVE", "CLOSED"}


def test_reference_code_migration_canonicalises_taxonomy(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'canonical-references.db'}"
    _run_migrations(db_url, "0120_sevadar_attendance_corrections")

    engine = create_engine(db_url)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO centre (id, name, code, created_at, updated_at) "
                "VALUES ('centre-reference', 'Reference Centre', 'REF', "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            )
        )
        connection.execute(
            text(
                "INSERT INTO legacy_configuration_code "
                "(id, field_name, field_value, sequence, created_at, updated_at) "
                "VALUES ('legacy-code', 'Event Type', 'REGS', 1, "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            )
        )
        connection.execute(
            text(
                "INSERT INTO event_type "
                "(id, code, name, is_active, created_at, updated_at) "
                "VALUES (:id, :code, :name, 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            [
                {"id": "event-regular", "code": "REGS", "name": "Satsang"},
                {"id": "event-master", "code": "MASTR", "name": "Satsang"},
            ],
        )
        connection.execute(
            text(
                "INSERT INTO seva_area "
                "(id, parent_centre_id, parent_id, event_type_id, name, code, depth, "
                "sort_order, is_active, created_at, updated_at) "
                "VALUES (:id, 'centre-reference', :parent_id, :event_type_id, :name, "
                ":code, :depth, 0, 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            [
                {
                    "id": "category-regular",
                    "parent_id": None,
                    "event_type_id": "event-regular",
                    "name": "Administration",
                    "code": "REGS.ADMTN",
                    "depth": 0,
                },
                {
                    "id": "area-raw",
                    "parent_id": "category-regular",
                    "event_type_id": "event-regular",
                    "name": "EXTCTR",
                    "code": "REGS.ADMTN.EXTCTR",
                    "depth": 1,
                },
                {
                    "id": "area-regular",
                    "parent_id": "category-regular",
                    "event_type_id": "event-regular",
                    "name": "Accounting",
                    "code": "REGS.ADMTN.ACCO",
                    "depth": 1,
                },
                {
                    "id": "category-master",
                    "parent_id": None,
                    "event_type_id": "event-master",
                    "name": "Administration",
                    "code": "MASTR.ADMTN",
                    "depth": 0,
                },
            ],
        )
    engine.dispose()

    _run_migrations(db_url)

    engine = create_engine(db_url)
    with engine.connect() as connection:
        event_types = connection.execute(text("SELECT id, code FROM event_type ORDER BY id")).all()
        areas = connection.execute(
            text(
                "SELECT id, code FROM seva_area "
                "WHERE id IN ('area-regular', 'category-master', 'category-regular') "
                "ORDER BY id"
            )
        ).all()
        raw_area = connection.execute(
            text("SELECT name, code FROM seva_area WHERE id = 'area-raw'")
        ).one()
        legacy_codes = connection.execute(text("SELECT id FROM legacy_configuration_code")).all()
        updated_at_triggers = (
            connection.execute(
                text(
                    "SELECT name FROM sqlite_master WHERE type = 'trigger' "
                    "AND name IN ("
                    "'trg_event_type_updated_at', "
                    "'trg_event_type_updated_at_not_null', "
                    "'trg_seva_area_updated_at', "
                    "'trg_seva_area_updated_at_not_null'"
                    ")"
                )
            )
            .scalars()
            .all()
        )
    engine.dispose()

    assert event_types == [
        ("event-master", "master_tour"),
        ("event-regular", "regular_seva"),
    ]
    assert areas == [
        ("area-regular", "regular_seva.administration.accounting"),
        ("category-master", "master_tour.administration"),
        ("category-regular", "regular_seva.administration"),
    ]
    assert legacy_codes == []
    assert set(updated_at_triggers) == {
        "trg_event_type_updated_at",
        "trg_event_type_updated_at_not_null",
        "trg_seva_area_updated_at",
        "trg_seva_area_updated_at_not_null",
    }
    assert raw_area == ("Unlabelled area", "regular_seva.administration.unlabelled_area")


def test_domain_migration_maps_legacy_sangat_values(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'legacy-domain.db'}"
    _run_migrations(db_url, "0114_merge_certificate_and_role_heads")

    engine = create_engine(db_url)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO centre (id, name, code, created_at, updated_at) "
                "VALUES (:id, :name, :code, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {"id": "legacy-centre", "name": "Legacy Centre", "code": "LEGACY"},
        )
        connection.execute(
            text(
                "INSERT INTO sangat "
                "(id, centre_id, first_name, last_name, gender, title, status, "
                "created_at, updated_at) "
                "VALUES (:id, 'legacy-centre', :first_name, 'Person', :gender, :title, :status, "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            [
                {
                    "id": "legacy-male",
                    "first_name": "Legacy Male",
                    "gender": "M",
                    "title": "Mr",
                    "status": "ACTIVE",
                },
                {
                    "id": "legacy-female",
                    "first_name": "Legacy Female",
                    "gender": "F",
                    "title": "Mrs",
                    "status": "DECEASED",
                },
                {
                    "id": "legacy-other",
                    "first_name": "Legacy Other",
                    "gender": "O",
                    "title": "Dr",
                    "status": "MOVED",
                },
                {
                    "id": "legacy-unknown",
                    "first_name": "Legacy Unknown",
                    "gender": "U",
                    "title": "Other",
                    "status": "INACTIVE",
                },
            ],
        )
    engine.dispose()

    _run_migrations(db_url)

    engine = create_engine(db_url)
    with engine.connect() as connection:
        values = connection.execute(
            text("SELECT gender, title, status FROM sangat ORDER BY id")
        ).all()
    engine.dispose()
    assert values == [
        ("FEMALE", "MRS", "INACTIVE"),
        ("MALE", "MR", "ACTIVE"),
        (None, "OTHER", "MOVED_INTERSTATE"),
        (None, "OTHER", "INACTIVE"),
    ]


def test_person_schema_does_not_expose_sevadar_owned_fields() -> None:
    assert {"email", "birth_year", "current_occupation"}.isdisjoint(SangatCreate2.model_fields)
    assert "email" in SevadarRegister.model_fields
    assert {"verified", "last_verified_at"}.isdisjoint(Sevadar.model_fields)
    assert "email" in Sevadar.model_fields
    assert {"verified", "last_verified_at"}.isdisjoint(SevadarRegister.model_fields)
    assert {"verified", "last_verified_at"}.isdisjoint(SevdarRead.model_fields)


def test_sangat_model_removes_sevadar_owned_fields() -> None:
    assert {"email", "birth_year", "current_occupation"}.isdisjoint(Sangat.model_fields)


def test_direct_update_refreshes_updated_at(migrated_session: Session) -> None:
    old_timestamp = datetime(2000, 1, 1)
    centre = Centre(name="Melbourne", code="MEL", updated_at=old_timestamp)
    migrated_session.add(centre)
    migrated_session.commit()

    migrated_session.execute(
        text("UPDATE centre SET name = :name WHERE id = :id"),
        {"name": "Melbourne Updated", "id": centre.id},
    )
    migrated_session.commit()

    updated_at = migrated_session.execute(
        text("SELECT updated_at FROM centre WHERE id = :id"), {"id": centre.id}
    ).scalar_one()
    assert datetime.fromisoformat(str(updated_at)) > old_timestamp


def test_seva_demand_integrity_survives_migration(migrated_session: Session) -> None:
    checks = inspect(migrated_session.bind).get_check_constraints("seva_demand")
    assert any(check.get("name") == "ck_seva_demand_required_count" for check in checks)

    centre = Centre(name="Integrity Centre", code="INT-DEMAND")
    event_type = EventType(code="ET-INT", name="Integrity type")
    category = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event_type.id,
        name="Integrity category",
        code="CAT.INT-DEMAND",
        depth=0,
    )
    event = Event(
        centre_id=centre.id,
        event_type_id=event_type.id,
        name="Integrity event",
    )
    migrated_session.add_all([centre, event_type, category, event])
    migrated_session.commit()

    migrated_session.add(
        SevaDemand(
            event_id=event.id,
            seva_area_id=category.id,
            required_count=-1,
        )
    )
    with pytest.raises(IntegrityError):
        migrated_session.commit()
    migrated_session.rollback()


@pytest.mark.parametrize(
    ("tampered_timestamp", "is_future"),
    ((datetime(2000, 1, 1), False), (datetime(2099, 1, 1), True)),
)
def test_direct_timestamp_override_is_replaced_by_database_time(
    migrated_session: Session, tampered_timestamp: datetime, is_future: bool
) -> None:
    centre = Centre(name="Melbourne", code="MEL", updated_at=datetime(2000, 1, 1))
    migrated_session.add(centre)
    migrated_session.commit()

    captured_before = datetime.now(UTC)
    migrated_session.execute(
        text("UPDATE centre SET name = :name, updated_at = :updated_at WHERE id = :id"),
        {"name": "Tamper Attempt", "updated_at": tampered_timestamp, "id": centre.id},
    )
    migrated_session.commit()

    raw_updated_at = migrated_session.execute(
        text("SELECT updated_at FROM centre WHERE id = :id"), {"id": centre.id}
    ).scalar_one()
    captured_after = datetime.now(UTC)
    updated_at = datetime.fromisoformat(str(raw_updated_at)).replace(tzinfo=UTC)
    assert captured_before - timedelta(seconds=1) <= updated_at
    assert updated_at <= captured_after + timedelta(seconds=1)
    assert updated_at.microsecond == 0
    assert updated_at != tampered_timestamp.replace(tzinfo=UTC)
    if is_future:
        assert updated_at < tampered_timestamp.replace(tzinfo=UTC)
    else:
        assert updated_at > tampered_timestamp.replace(tzinfo=UTC)


def test_direct_null_updated_at_is_rejected(migrated_session: Session) -> None:
    old_timestamp = datetime(2000, 1, 1)
    centre = Centre(name="Melbourne", code="MEL", updated_at=old_timestamp)
    migrated_session.add(centre)
    migrated_session.commit()

    with pytest.raises(IntegrityError, match="updated_at cannot be NULL"):
        migrated_session.execute(
            text("UPDATE centre SET updated_at = NULL WHERE id = :id"), {"id": centre.id}
        )
        migrated_session.commit()
    migrated_session.rollback()

    stored = migrated_session.execute(
        text("SELECT updated_at FROM centre WHERE id = :id"), {"id": centre.id}
    ).scalar_one()
    assert datetime.fromisoformat(str(stored)) == old_timestamp


def test_sangat_rename_updates_child_foreign_keys(migrated_session: Session) -> None:
    for table in (
        "sangat_address",
        "family_sangat",
        "sevadar",
        "waitlist_entry",
        "rotation_proposal",
        "rotation_lead_feedback",
    ):
        foreign_keys = migrated_session.execute(text(f'PRAGMA foreign_key_list("{table}")')).all()
        assert any(
            row[2] == "sangat" and row[3] == "sangat_id" and row[4] == "id" for row in foreign_keys
        )
    trigger_names = {
        row[0]
        for row in migrated_session.execute(
            text("SELECT name FROM sqlite_master WHERE type = 'trigger'")
        )
    }
    assert {
        "trg_sangat_updated_at",
        "trg_sangat_address_updated_at",
        "trg_family_sangat_updated_at",
        "trg_sevadar_updated_at",
    } <= trigger_names


def test_sangat_rename_downgrades_and_reapplies(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'sangat-rename.db'}"
    _run_migrations(db_url, "0053_utc_datetime_authority")
    previous_db_url = os.environ.get("DB_URL")
    os.environ["DB_URL"] = db_url
    try:
        config = Config("alembic.ini")
        config.set_main_option("sqlalchemy.url", db_url)
        command.downgrade(config, "0044_sangat_attendance_integrity")

        engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
        event.listen(engine, "connect", configure_sqlite_connection)
        with Session(engine) as session:
            tables = {
                row[0]
                for row in session.execute(
                    text("SELECT name FROM sqlite_master WHERE type = 'table'")
                )
            }
            assert "member" in tables
            assert "member_address" in tables
            assert "family_member" in tables
            assert "sangat" not in tables
            assert "sangat_address" not in tables
            assert "family_sangat" not in tables
            assert (
                session.execute(
                    text("SELECT code FROM permission WHERE code = 'member.read'")
                ).scalar_one()
                == "member.read"
            )
            for table in ("member_address", "family_member", "sevadar"):
                columns = {row[1] for row in session.execute(text(f'PRAGMA table_info("{table}")'))}
                assert "member_id" in columns
                assert "sangat_id" not in columns
        engine.dispose()

        command.upgrade(config, "head")
        engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
        event.listen(engine, "connect", configure_sqlite_connection)
        with Session(engine) as session:
            tables = {
                row[0]
                for row in session.execute(
                    text("SELECT name FROM sqlite_master WHERE type = 'table'")
                )
            }
            assert "sangat" in tables
            assert "sangat_address" in tables
            assert "family_sangat" in tables
            assert "member" not in tables
            assert "member_address" not in tables
            assert "family_member" not in tables
            assert (
                session.execute(
                    text("SELECT code FROM permission WHERE code = 'sangat.read'")
                ).scalar_one()
                == "sangat.read"
            )
            for table in ("sangat_address", "family_sangat", "sevadar"):
                columns = {row[1] for row in session.execute(text(f'PRAGMA table_info("{table}")'))}
                assert "sangat_id" in columns
                assert "member_id" not in columns
        engine.dispose()
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url


def test_sangat_required_identity_migration_preflights_and_preserves_triggers(
    tmp_path: Path,
) -> None:
    db_url = f"sqlite:///{tmp_path / 'sangat-required-identity.db'}"
    _run_migrations(db_url, "0128_rotation_cycle_open_uniqueness")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with Session(engine) as session:
            centre = insert_historical_centre(session, name="Melbourne", code="MEL-IDENTITY")
            insert_historical_centre(session, name="Launceston", code="LST")
            insert_historical_centre(session, name="Hobart", code="HBA")
            session.execute(
                text(
                    "INSERT INTO sangat "
                    "(id, centre_id, first_name, last_name, status, contact_preference, "
                    "created_at, updated_at) VALUES "
                    "('sangat-blank', :centre_id, ' ', NULL, 'ACTIVE', 'UNSPECIFIED', "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                ),
                {"centre_id": centre.id},
            )
            session.execute(
                text(
                    "INSERT INTO sangat "
                    "(id, centre_id, first_name, last_name, status, contact_preference, "
                    "created_at, updated_at) VALUES "
                    "('sangat-repairable', :centre_id, 'Harpreet', NULL, "
                    "'ACTIVE', 'UNSPECIFIED', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                ),
                {"centre_id": centre.id},
            )
            session.execute(
                text(
                    "INSERT INTO sangat_address "
                    "(id, sangat_id, address_type, country, is_primary, created_at, updated_at) "
                    "VALUES ('address-repairable', 'sangat-repairable', 'HOME', "
                    "'Australia', 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )
            session.commit()
            before = {
                row[0]
                for row in session.execute(
                    text("SELECT name FROM sqlite_master WHERE type = 'trigger'")
                )
            }
    finally:
        engine.dispose()

    with pytest.raises(RuntimeError, match="0129 cannot require sangat names"):
        _run_migrations(db_url)

    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with Session(engine) as session:
            session.execute(
                text(
                    "UPDATE sangat SET first_name = 'Harpreet', last_name = 'Kaur' "
                    "WHERE id = 'sangat-blank'"
                )
            )
            session.commit()
    finally:
        engine.dispose()

    _run_migrations(db_url)
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)

    try:
        with Session(engine) as session:
            columns = {
                row[1]: row[3] for row in session.execute(text("PRAGMA table_info('sangat')"))
            }
            after = {
                row[0]
                for row in session.execute(
                    text("SELECT name FROM sqlite_master WHERE type = 'trigger'")
                )
            }
            repaired_last_name = session.execute(
                text("SELECT last_name FROM sangat WHERE id = 'sangat-repairable'")
            ).scalar_one()
            address_owner = session.execute(
                text("SELECT sangat_id FROM sangat_address WHERE id = 'address-repairable'")
            ).scalar_one()
            repair_audit_count = session.execute(
                text(
                    "SELECT COUNT(*) FROM audit_log "
                    "WHERE action = 'sangat.last_name.system_repair' "
                    "AND entity_id = 'sangat-repairable'"
                )
            ).scalar_one()
            foreign_key_violations = session.execute(text("PRAGMA foreign_key_check")).all()
    finally:
        engine.dispose()

    assert columns["first_name"] == 1
    assert repaired_last_name == "Harpreet"
    assert address_owner == "sangat-repairable"
    assert repair_audit_count == 1
    assert foreign_key_violations == []
    assert columns["last_name"] == 1
    dropped_with_bulk_tables = {
        name
        for name in before
        if name.startswith(("trg_attendance_bulk_operation_", "trg_attendance_bulk_chunk_"))
    }
    assert before - dropped_with_bulk_tables <= after


def test_attendance_reconciliation_downgrade_removes_circular_fk_safely(
    tmp_path: Path,
) -> None:
    db_url = f"sqlite:///{tmp_path / 'attendance-reconciliation-downgrade.db'}"
    _run_migrations(db_url, "head")
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", db_url)

    previous_db_url = os.environ.get("DB_URL")
    os.environ["DB_URL"] = db_url
    try:
        command.downgrade(config, "0103_certificate_gate_review_state")
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url

    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with Session(engine) as session:
            tables = {
                row[0]
                for row in session.execute(
                    text("SELECT name FROM sqlite_master WHERE type = 'table'")
                )
            }
            assert {
                "attendance_import_batch",
                "attendance_intake_record",
                "attendance_reconciliation_decision",
            }.isdisjoint(tables)
    finally:
        engine.dispose()


def test_sangat_rename_migrates_alias_entity_type_and_active_key(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'sangat-alias.db'}"
    _run_migrations(db_url, "0044_sangat_attendance_integrity")
    old_key = hashlib.sha256(
        json.dumps(
            ["test", "legacy", "member", "001", None],
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    previous_db_url = os.environ.get("DB_URL")
    os.environ["DB_URL"] = db_url
    try:
        config = Config("alembic.ini")
        config.set_main_option("sqlalchemy.url", db_url)
        engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
        event.listen(engine, "connect", configure_sqlite_connection)
        with Session(engine) as session:
            session.execute(
                text("UPDATE permission SET code = 'member.read' WHERE code = 'sangat.read'")
            )
            session.execute(
                text(
                    "INSERT INTO external_identifier_alias "
                    "(id, source_system, namespace, identifier_type, entity_type, external_id, "
                    "site_scope, entity_uuid, valid_from, provenance, active_key, created_at, "
                    "updated_at) VALUES "
                    "('alias-1', 'test', 'legacy', 'LEGACY', 'member', '001', NULL, "
                    "'sangat-1', :now, '{}', :active_key, :now, :now)"
                ),
                {"now": datetime(2026, 1, 1), "active_key": old_key},
            )
            session.commit()
        engine.dispose()

        command.upgrade(config, "head")
        engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
        event.listen(engine, "connect", configure_sqlite_connection)
        with Session(engine) as session:
            alias = session.execute(
                text(
                    "SELECT entity_type, active_key FROM external_identifier_alias "
                    "WHERE id = 'alias-1'"
                )
            ).one()
            expected_key = hashlib.sha256(
                json.dumps(
                    ["test", "legacy", "sangat", "001", None],
                    ensure_ascii=False,
                    separators=(",", ":"),
                ).encode()
            ).hexdigest()
            assert alias.entity_type == "sangat"
            assert alias.active_key == expected_key
            assert alias.active_key != old_key
        engine.dispose()
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url


def test_domain_contracts_recovers_empty_stale_sangat_batch_table(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'domain-contracts-stale-temp.db'}"
    _run_migrations(db_url, "0114_merge_certificate_and_role_heads")

    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    sangat_id = new_uuid()
    with Session(engine) as session:
        centre = insert_historical_centre(session, name="Melbourne", code="MEL")
        session.execute(
            text(
                "INSERT INTO sangat "
                "(id, centre_id, status, contact_preference, created_at, updated_at) "
                "VALUES (:id, :centre_id, 'ACTIVE', 'UNSPECIFIED', "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {"id": sangat_id, "centre_id": centre.id},
        )
        session.execute(
            text(
                'CREATE TABLE "_alembic_tmp_sangat" ('
                "id VARCHAR(36) NOT NULL PRIMARY KEY, "
                "updated_at DATETIME NOT NULL)"
            )
        )
        session.commit()
    engine.dispose()

    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", db_url)
    previous_db_url = os.environ.get("DB_URL")
    os.environ["DB_URL"] = db_url
    try:
        command.upgrade(config, "0115_domain_contracts")
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url

    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with Session(engine) as session:
            assert session.execute(text("SELECT COUNT(*) FROM sangat")).scalar_one() == 1
            assert session.execute(text("SELECT id FROM sangat")).scalar_one() == sangat_id
            assert (
                session.execute(
                    text(
                        "SELECT COUNT(*) FROM sqlite_master "
                        "WHERE type = 'table' AND name = '_alembic_tmp_sangat'"
                    )
                ).scalar_one()
                == 0
            )
    finally:
        engine.dispose()


def test_domain_contracts_recovery_locks_before_count(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'domain-contracts-lock.db'}"
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with engine.begin() as connection:
        connection.execute(
            text(
                'CREATE TABLE "_alembic_tmp_sangat" ('
                "id VARCHAR(36) NOT NULL PRIMARY KEY, "
                "updated_at DATETIME NOT NULL)"
            )
        )

    writer_started = threading.Event()
    writer_finished = threading.Event()
    writer_errors: list[Exception] = []

    def insert_after_count_starts() -> None:
        try:
            with engine.begin() as writer:
                writer_started.set()
                writer.execute(
                    text(
                        'INSERT INTO "_alembic_tmp_sangat" (id, updated_at) '
                        "VALUES ('late-row', CURRENT_TIMESTAMP)"
                    )
                )
        except Exception as exc:
            writer_errors.append(exc)
        finally:
            writer_finished.set()

    writer_thread: threading.Thread | None = None

    def start_writer_before_count(
        _connection, _cursor, statement, _parameters, _context, _executemany
    ) -> None:
        nonlocal writer_thread
        if statement == 'SELECT COUNT(*) FROM "_alembic_tmp_sangat"' and writer_thread is None:
            writer_thread = threading.Thread(target=insert_after_count_starts)
            writer_thread.start()
            assert writer_started.wait(timeout=2)
            assert not writer_finished.wait(timeout=0.2)

    recovery = engine.connect()
    event.listen(recovery, "before_cursor_execute", start_writer_before_count)
    try:
        migration = importlib.import_module("app.alembic.versions.0115_domain_contracts")
        migration._recover_stale_sangat_temp_table(recovery)
        recovery.commit()
    finally:
        event.remove(recovery, "before_cursor_execute", start_writer_before_count)
        recovery.rollback()
        recovery.close()
        if writer_thread is not None:
            writer_thread.join(timeout=5)
        engine.dispose()

    assert writer_thread is not None
    assert not writer_thread.is_alive()
    assert writer_errors
    assert "no such table" in str(writer_errors[0]).lower()


def test_domain_contracts_rejects_non_empty_stale_sangat_batch_table(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'domain-contracts-non-empty-temp.db'}"
    _run_migrations(db_url, "0114_merge_certificate_and_role_heads")

    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with Session(engine) as session:
        session.execute(
            text(
                'CREATE TABLE "_alembic_tmp_sangat" ('
                "id VARCHAR(36) NOT NULL PRIMARY KEY, "
                "updated_at DATETIME NOT NULL)"
            )
        )
        session.execute(
            text(
                'INSERT INTO "_alembic_tmp_sangat" (id, updated_at) '
                "VALUES ('stale-row', CURRENT_TIMESTAMP)"
            )
        )
        session.commit()
    engine.dispose()

    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", db_url)
    previous_db_url = os.environ.get("DB_URL")
    os.environ["DB_URL"] = db_url
    try:
        with pytest.raises(RuntimeError, match="_alembic_tmp_sangat contains 1 row"):
            command.upgrade(config, "0115_domain_contracts")
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url

    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with Session(engine) as session:
            assert (
                session.execute(text('SELECT COUNT(*) FROM "_alembic_tmp_sangat"')).scalar_one()
                == 1
            )
            assert (
                session.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0114_merge_certificate_and_role_heads"
            )
    finally:
        engine.dispose()


def test_updated_at_integrity_migration_rolls_back_and_reapplies(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'updated-at.db'}"
    _run_migrations(db_url, "0053_utc_datetime_authority")
    previous_db_url = os.environ.get("DB_URL")
    os.environ["DB_URL"] = db_url
    try:
        config = Config("alembic.ini")
        config.set_main_option("sqlalchemy.url", db_url)
        command.downgrade(config, "0040_attendance_provenance")

        engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
        event.listen(engine, "connect", configure_sqlite_connection)
        with Session(engine) as session:
            trigger_names = session.execute(
                text(
                    "SELECT name FROM sqlite_master WHERE type = 'trigger' "
                    "AND name = 'trg_centre_updated_at'"
                )
            ).all()
        engine.dispose()
        assert trigger_names == []

        command.upgrade(config, "head")
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url


def test_updated_at_authority_downgrade_restores_conditional_trigger(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'updated-at-downgrade.db'}"
    _run_migrations(db_url, "0048_seva_demand_integrity")
    previous_db_url = os.environ.get("DB_URL")
    os.environ["DB_URL"] = db_url
    try:
        config = Config("alembic.ini")
        config.set_main_option("sqlalchemy.url", db_url)
        command.upgrade(config, "0049_updated_at_authority")

        engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
        event.listen(engine, "connect", configure_sqlite_connection)
        with Session(engine) as session:
            strict_triggers = {
                row[0]
                for row in session.execute(
                    text("SELECT name FROM sqlite_master WHERE type = 'trigger'")
                )
            }
        engine.dispose()
        assert "trg_centre_updated_at_not_null" in strict_triggers

        command.downgrade(config, "0048_seva_demand_integrity")
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url

    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        future_timestamp = datetime(2099, 1, 1)
        with Session(engine) as session:
            trigger_sql = session.execute(
                text("SELECT sql FROM sqlite_master WHERE name = 'trg_centre_updated_at'")
            ).scalar_one()
            trigger_names = {
                row[0]
                for row in session.execute(
                    text("SELECT name FROM sqlite_master WHERE type = 'trigger'")
                )
            }
            centre_id = new_uuid()
            session.execute(
                text(
                    "INSERT INTO centre "
                    "(id, name, code, state, street_address, suburb, postcode, is_active, "
                    "notes, created_at, updated_at, centre_type, parent_centre_id, timezone) "
                    "VALUES (:id, :name, :code, :state, NULL, NULL, NULL, 1, NULL, "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, :centre_type, NULL, :timezone)"
                ),
                {
                    "id": centre_id,
                    "name": "Melbourne",
                    "code": "MEL",
                    "state": "VIC",
                    "centre_type": "PARENT",
                    "timezone": "Australia/Melbourne",
                },
            )
            session.commit()
            session.execute(
                text("UPDATE centre SET updated_at = :updated_at WHERE id = :id"),
                {"updated_at": future_timestamp, "id": centre_id},
            )
            session.commit()
            stored = session.execute(
                text("SELECT updated_at FROM centre WHERE id = :id"), {"id": centre_id}
            ).scalar_one()
        assert "trg_centre_updated_at_not_null" not in trigger_names
        assert "trg_seva_demand_updated_at" not in trigger_names
        assert 'NEW."updated_at" = OLD."updated_at"' in trigger_sql
        assert datetime.fromisoformat(str(stored)) == future_timestamp
    finally:
        engine.dispose()


def test_rotation_cycle_migration_allows_finished_history(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'rotation-cycle-uniqueness.db'}"
    _run_migrations(db_url, "0122_merge_rotation_and_canonical_heads")

    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with Session(engine) as session:
            centre = insert_historical_centre(
                session,
                name="Rotation Centre",
                code="ROTATION",
            )
            session.execute(
                text(
                    "INSERT INTO event_type "
                    "(id, code, name, is_active, created_at, updated_at) "
                    "VALUES ('rotation-event', 'rotation', 'Rotation', 1, "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )
            session.execute(
                text(
                    "INSERT INTO seva_area "
                    "(id, parent_centre_id, event_type_id, name, code, depth, "
                    "sort_order, is_active, created_at, updated_at) "
                    "VALUES ('rotation-area', :centre_id, 'rotation-event', "
                    "'Rotation', 'rotation', 0, 0, 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                ),
                {"centre_id": centre.id},
            )
            session.commit()

        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO rotation_cycle "
                    "(id, centre_id, category_area_id, name, cycle_year, status, "
                    "created_at, updated_at) "
                    "VALUES ('rotation-cycle-1', :centre_id, 'rotation-area', "
                    "'Completed cycle', 2026, 'COMPLETE', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                ),
                {"centre_id": centre.id},
            )
    finally:
        engine.dispose()

    _run_migrations(db_url)

    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO rotation_cycle "
                    "(id, centre_id, category_area_id, name, cycle_year, status, "
                    "created_at, updated_at) "
                    "VALUES ('rotation-cycle-2', :centre_id, 'rotation-area', "
                    "'Second completed cycle', 2026, 'COMPLETE', "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                ),
                {"centre_id": centre.id},
            )
            connection.execute(
                text(
                    "INSERT INTO rotation_cycle "
                    "(id, centre_id, category_area_id, name, cycle_year, status, "
                    "created_at, updated_at) "
                    "VALUES ('rotation-cycle-3', :centre_id, 'rotation-area', "
                    "'Open cycle', 2026, 'DRAFT', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                ),
                {"centre_id": centre.id},
            )

        with pytest.raises(IntegrityError):
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO rotation_cycle "
                        "(id, centre_id, category_area_id, name, cycle_year, status, "
                        "created_at, updated_at) "
                        "VALUES ('rotation-cycle-4', :centre_id, 'rotation-area', "
                        "'Second open cycle', 2026, 'IN_REVIEW', "
                        "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                    ),
                    {"centre_id": centre.id},
                )
    finally:
        engine.dispose()
