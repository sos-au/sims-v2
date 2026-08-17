"""Regression tests for legacy certificate migration helpers."""

import sqlite3
from datetime import date

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from scripts import migrate_certificates
from scripts.migrate_certificates import (
    _certificate_exists,
    _insert_certificate_rows,
    build_certificate_codes,
    build_sevadar_map,
    parse_legacy_expiry,
    require_complete_certificate_type_mapping,
    require_complete_sevadar_mapping,
    stable_certificate_code,
    validate_legacy_certificate_catalog,
)


@pytest.mark.unit
def test_certificate_codes_are_stable_and_include_wwcc() -> None:
    rows = [
        {"id": 2, "name": "Working With Children Check"},
        {"id": 1, "name": "Police Check"},
    ]

    assert build_certificate_codes(rows) == {1: "POLICE_CHECK", 2: "WWCC"}


@pytest.mark.unit
def test_duplicate_certificate_names_get_stable_bounded_codes() -> None:
    rows = [
        {"id": 1, "name": "A_3"},
        {"id": 2, "name": "A"},
        {"id": 3, "name": "A"},
        {"id": 4, "name": "A certificate name that is far too long " * 2},
        {"id": 5, "name": "A certificate name that is far too long " * 2},
    ]

    codes = build_certificate_codes(rows)

    assert len(codes) == 5
    assert len(set(codes.values())) == 5
    assert all(len(code) <= 32 for code in codes.values())
    assert stable_certificate_code("Working With Children", 3, {}) == "WWCC"


@pytest.mark.unit
def test_sevadar_mapping_rejects_ambiguous_legacy_ids() -> None:
    with pytest.raises(RuntimeError, match="Ambiguous target sevadar mapping"):
        build_sevadar_map(
            [
                {"legacy_sevadar_id": 42, "sid": "target-1", "centre_id": "centre-1"},
                {"legacy_sevadar_id": 42, "sid": "target-2", "centre_id": "centre-1"},
            ]
        )


@pytest.mark.unit
def test_duplicate_legacy_certificate_names_fail_before_writes() -> None:
    with pytest.raises(RuntimeError, match="duplicate legacy certificate name"):
        validate_legacy_certificate_catalog(
            [{"id": 1, "name": "Police Check"}, {"id": 2, "name": "Police Check"}]
        )


@pytest.mark.unit
def test_certificate_type_mapping_rejects_missing_source_type() -> None:
    with pytest.raises(RuntimeError, match=r"missing certificate types \(99\)"):
        require_complete_certificate_type_mapping(
            [{"cert_type_legacy_id": 99}],
            [{"id": 1}],
        )


@pytest.mark.unit
@pytest.mark.parametrize("value", [0, False, "not-a-date", "2030-01-01garbage"])
def test_malformed_expiry_fails_reconciliation(value: object) -> None:
    with pytest.raises(RuntimeError, match="invalid expiry date for legacy certificate 9"):
        parse_legacy_expiry(value, 9)


@pytest.mark.unit
def test_certificate_migration_requires_complete_sevadar_mapping() -> None:
    with pytest.raises(RuntimeError, match=r"missing legacy IDs \(42\)"):
        require_complete_sevadar_mapping(
            [{"legacy_sevadar_id": 42}],
            {},
        )


@pytest.mark.unit
def test_certificate_rerun_detects_existing_exact_row() -> None:
    engine = create_engine("sqlite://")
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE sevadar_certificate ("
                    "sevadar_id TEXT, certificate_type_id TEXT, id_number TEXT, expiry_date DATE)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO sevadar_certificate "
                    "(sevadar_id, certificate_type_id, id_number, expiry_date) "
                    "VALUES ('sevadar-1', 'type-1', 'CERT-1', '2030-01-01')"
                )
            )

            assert _certificate_exists(
                conn,
                sevadar_id="sevadar-1",
                certificate_type_id="type-1",
                id_number="CERT-1",
                expiry_date=date(2030, 1, 1),
            )
            assert not _certificate_exists(
                conn,
                sevadar_id="sevadar-1",
                certificate_type_id="type-1",
                id_number="CERT-2",
                expiry_date=date(2030, 1, 1),
            )
    finally:
        engine.dispose()


@pytest.mark.unit
def test_certificate_write_rolls_back_catalogue_on_late_failure() -> None:
    engine = create_engine("sqlite://")
    try:
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE certificate_type (id TEXT PRIMARY KEY, name TEXT)"))
            conn.execute(
                text(
                    "CREATE TABLE sevadar_certificate ("
                    "id TEXT PRIMARY KEY, sevadar_id TEXT, certificate_type_id TEXT, "
                    "id_number TEXT CHECK (id_number <> 'BAD'), expiry_date DATE, "
                    "file_id TEXT, created_at TEXT, updated_at TEXT)"
                )
            )

        with pytest.raises(IntegrityError):
            with engine.begin() as conn:
                conn.execute(
                    text("INSERT INTO certificate_type (id, name) VALUES ('type-1', 'WWCC')")
                )
                _insert_certificate_rows(
                    conn,
                    [
                        {
                            "legacy_sevadar_id": 42,
                            "legacy_certificate_id": 9,
                            "cert_type_legacy_id": 7,
                            "cert_id_str": "BAD",
                            "expiry_date": None,
                        }
                    ],
                    {42: ("sevadar-1", "centre-1")},
                    {(7, "centre-1"): "type-1"},
                )

        with engine.connect() as conn:
            assert conn.execute(text("SELECT COUNT(*) FROM certificate_type")).scalar_one() == 0
    finally:
        engine.dispose()


@pytest.mark.unit
@pytest.mark.parametrize(
    ("legacy_id_number", "expect_failure"),
    [("WWCC-42", False), ("BAD", True)],
)
def test_certificate_migration_main_is_atomic_and_idempotent(
    tmp_path,
    legacy_id_number: str,
    expect_failure: bool,
) -> None:
    legacy_path = tmp_path / "legacy.db"
    legacy = sqlite3.connect(legacy_path)
    try:
        legacy.executescript(
            """
            CREATE TABLE sevamgmt_certificate (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                requires_id INTEGER NOT NULL,
                requires_exp_dt INTEGER NOT NULL,
                add_to_seva_report INTEGER NOT NULL
            );
            CREATE TABLE sevamgmt_sevadar_certificate (
                id INTEGER PRIMARY KEY,
                sevadar_id INTEGER NOT NULL,
                cert_name_id INTEGER NOT NULL,
                cert_id TEXT,
                expiry_date TEXT
            );
            INSERT INTO sevamgmt_certificate VALUES (7, 'Working With Children Check', 1, 1, 1);
            """
        )
        legacy.execute(
            "INSERT INTO sevamgmt_sevadar_certificate VALUES (?, ?, ?, ?, ?)",
            (9, 42, 7, legacy_id_number, "2030-01-01"),
        )
        legacy.commit()
    finally:
        legacy.close()

    target_url = f"sqlite:///{tmp_path / 'target.db'}"
    target = create_engine(target_url)
    try:
        with target.begin() as conn:
            conn.exec_driver_sql("CREATE TABLE centre (id TEXT PRIMARY KEY)")
            conn.exec_driver_sql("CREATE TABLE sangat (id TEXT PRIMARY KEY, centre_id TEXT)")
            conn.exec_driver_sql(
                "CREATE TABLE sevadar ("
                "id TEXT PRIMARY KEY, sangat_id TEXT, legacy_sevadar_id INTEGER)"
            )
            conn.exec_driver_sql(
                "CREATE TABLE certificate_type ("
                "id TEXT PRIMARY KEY, centre_id TEXT, name TEXT, code TEXT, "
                "requires_id_number INTEGER, requires_expiry INTEGER, show_on_report INTEGER, "
                "created_at TEXT, updated_at TEXT)"
            )
            conn.exec_driver_sql(
                "CREATE TABLE sevadar_certificate ("
                "id TEXT PRIMARY KEY, sevadar_id TEXT, certificate_type_id TEXT, "
                "id_number TEXT CHECK (id_number <> 'BAD'), expiry_date DATE, "
                "file_id TEXT, created_at TEXT, updated_at TEXT)"
            )
            conn.exec_driver_sql("INSERT INTO centre VALUES ('centre-1')")
            conn.exec_driver_sql("INSERT INTO sangat VALUES ('sangat-1', 'centre-1')")
            conn.exec_driver_sql("INSERT INTO sevadar VALUES ('sevadar-1', 'sangat-1', 42)")
    finally:
        target.dispose()

    if expect_failure:
        with pytest.raises(IntegrityError):
            migrate_certificates.main(legacy_path=str(legacy_path), db_url=target_url)
    else:
        migrate_certificates.main(legacy_path=str(legacy_path), db_url=target_url)
        migrate_certificates.main(legacy_path=str(legacy_path), db_url=target_url)

    target = create_engine(target_url)
    try:
        with target.connect() as conn:
            assert conn.execute(text("SELECT COUNT(*) FROM certificate_type")).scalar_one() == (
                0 if expect_failure else 1
            )
            assert conn.execute(text("SELECT COUNT(*) FROM sevadar_certificate")).scalar_one() == (
                0 if expect_failure else 1
            )
            if not expect_failure:
                assert (
                    conn.execute(text("SELECT code FROM certificate_type")).scalar_one() == "WWCC"
                )
    finally:
        target.dispose()
